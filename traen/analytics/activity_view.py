"""Activity reads — recent-list and single-activity detail.

Extracted out of the CLI command so the query + envelope assembly live in one
session-injected place the MCP/REST adapters can call too. The list rows are a
typed domain result; the detail is an assembled dict (its 39 dynamic RICH_FIELDS
make strict per-field typing impractical), exactly the pragmatic shape used by the
other analytics envelopes.

**Two identities name an activity; the tools publish one.**

- ``activity_key`` is ``RawActivity.provider_activity_id`` — a Garmin activity id
  or a ``man_…`` key. It is the DURABLE one: every write verb takes it
  (``record_session_report``, ``delete_logged_activity``),
  and every durable link in the store is keyed on the raw row it names, because
  the raw row survives ``traen db retransform``.
- ``id`` is ``ActivityResult.id`` — the analytics row. It is TRANSIENT: every
  transform deletes the row and re-inserts a new one under a new uuid, so an id
  held across a retransform dangles. No tool publishes it since the toolkit
  evaluation (#1, 2026-10-17): ``activity_detail`` was the last to echo it
  (:func:`published_detail`).

:func:`resolve_activity` is the one resolver every activity tool goes through, and
it accepts either form — durable key first, id prefix second (``traen flag`` takes
either). Nothing outside this module is expected to know
which handle it was handed.

**The athlete's effort and words come from the post-session record as well as the
row.** Both reads bulk-load the page's records (``reports_by_raw_id``, one query) and
take the RPE and the feel through ``efficiency.resolve_effort`` with their source
(OD-1 of the 2026-10 bug hunt): on a device-synced session the row's own ``rpe`` and
``athlete_notes`` are empty, or a copy carried from a superseded self-report, so a read
of the columns alone showed no RPE and no notes on nearly every session (BH-09, BH-10).
The record is loaded for every row because its absence decides whether such a copy is
the athlete's rating (no record) or a stale one (``resolve_effort``).
"""

from __future__ import annotations

import copy
import datetime as dt
from typing import TYPE_CHECKING

from pydantic import BaseModel, ConfigDict
from sqlalchemy import String, cast, select
from sqlalchemy.orm import Session

from traen.analytics.activity_clock import untimed
from traen.analytics.efficiency import (
    EffortSource,
    decoupling_basis,
    decoupling_pct,
    resolve_effort,
    session_efficiency,
)
from traen.analytics.load_basis import run_load_gap
from traen.analytics.streams import read_stream
from traen.analytics.strength_execution import logged_sets
from traen.analytics.threshold_state.candidates import athlete_flagged
from traen.analytics.validity import grade_context, hr_provenance, hr_source_mix
from traen.db.models import ATHLETE_FLAGGED, ActivityResult, ActivitySplit, ActivityStream, RawActivity
from traen.enums import HrSource, LoadBasis, SportType
from traen.plan.loader import sessions_by_id
from traen.schemas.activity_detail import is_activity_key
from traen.schemas.strap_hr import strap_hr_of
from traen.swim_load import SWIM_TSS_PER_HOUR, swim_load
from traen.timezone import athlete_day, athlete_local, athlete_zone, utc_bounds_for_local_days
from traen.transformers.base import RICH_FIELDS, lap_splits, length_splits
from traen.transformers.garmin import is_trail_run

if TYPE_CHECKING:  # pragma: no cover - typing only
    from traen.db.session_report_models import SessionReport
    from traen.schemas.execution import SessionExecutionReport

# Per-lap fields worth an agent's tokens. Deliberately not the whole row: the
# rich per-lap running-dynamics columns (GCT, vertical oscillation, stride
# length) are noise in a coaching read and would multiply the payload by the lap
# count. Nulls are dropped per lap, so a swim lap costs a handful of keys.
#
# The two elevation columns earn their place (gap 8). Without them an agent sees
# per-km pace and HR with no terrain, so a kilometre that was slow and high-HR
# because it climbed is indistinguishable from one that was slow and high-HR
# because the athlete was tired — and on 2026-08-08 an agent read exactly that
# and reported fatigue. They are populated on 7 290 of 7 720 run laps and come
# off the FIT lap's own total_ascent/total_descent, the same provenance as the
# activity's summary column (and NOT the 5 s altitude stream, whose absolute
# scale disagrees with that column by a per-athlete factor — see
# analytics/validity/grade.py).
_SPLIT_FIELDS = (
    "split_order", "split_type", "duration_seconds", "distance_meters",
    "avg_pace", "avg_hr", "max_hr", "avg_power", "avg_cadence", "dominant_zone",
    "elevation_gain_m", "elevation_loss_m",
)

# Per-length fields (#319). A length is a small thing and a swim has a hundred
# of them, so only what a rep needs: where it sits in the stream, how long,
# how far (the pool length; absent on a rest), how many strokes and which.
_LENGTH_FIELDS = (
    "split_order", "split_type", "duration_seconds", "distance_meters",
    "stroke_count", "swim_stroke", "stream_offset_s",
)


#: The raw device encodings of the athlete's ratings: ``workout_rpe`` is CR10 × 10
#: (10-100) and ``feel`` a 0-100 grid. The detail publishes them resolved, on the
#: athlete's scales and with their source, never raw beside a 1-10 RPE and a 1-5 feel
#: (BH-42); the dashboard's record takes the watch's through ``efficiency.watch_effort``.
_RAW_RATING_FIELDS = frozenset({"workout_rpe", "feel"})

#: What the published ``activity_detail`` leaves out of :func:`activity_detail_view`'s
#: envelope (the toolkit evaluation's #1 and #6, 2026-10-17). ``id`` is the analytics row's
#: uuid, re-minted by every transform and taken by no write: the activity_key is the one
#: handle. ``garmin_load`` and Garmin's own time in zones are Garmin's answers, on its own
#: scale and its own zones (by default a share of HRmax), to the questions ``load`` and
#: ``zone_distribution`` / ``power_zone_distribution`` answer on traen's; side by side they
#: read as two loads (a Zwift ride's ``garmin_load: 138`` beside its ``load: 33.6``). They
#: stay stored, and the dashboard builds a payload of its own
#: (``pages/dashboard/activity_detail``) that shows them.
_UNPUBLISHED_DETAIL_FIELDS = frozenset({"id", "garmin_load", "garmin_hr_zones", "garmin_power_zones"})

#: Garmin's training effect has no traen counterpart, so the tool keeps it, gathered under
#: one key that says whose it is: each stored column and its name inside
#: ``garmin_training_effect``.
_GARMIN_TRAINING_EFFECT = {
    "aerobic_te": "aerobic",
    "anaerobic_te": "anaerobic",
    "te_label": "label",
    "aerobic_te_message": "aerobic_message",
    "anaerobic_te_message": "anaerobic_message",
}

#: The unit of every pace string the detail serves (``splits[].avg_pace``): minutes
#: per km, the column's convention for every sport (BH-13).
PACE_UNIT = "min/km"

#: The interval-adherence deltas the comparator stores as FRACTIONS under ``_pct``
#: names (``adherence.adherence_to_dict``: 0.05 is +5 %).
_ADHERENCE_DELTAS = ("duration_delta_pct", "distance_delta_pct", "target_delta_pct")
_ADHERENCE_SET_DELTAS = ("mean_duration_delta_pct", "mean_target_delta_pct")


def _row_dict(a: ActivityResult, report: SessionReport | None) -> dict:
    """The compact recent-list row (shared by the list and detail bases).

    ``date`` is the session's day on the ATHLETE'S calendar, never the UTC
    instant's: ``started_at`` is UTC, so a 23:00-local ride reads as the previous
    day under ``.date()`` while ``week_review``, the load days and the plan match
    all put it on the local day — one activity with two dates on two surfaces
    (audit §2.14, issue #206).

    ``report`` is the session's post-session record, which the caller bulk-loads:
    the RPE resolves through it first (``resolve_effort``), and its notes are the
    athlete's words as much as the column's are.
    """
    effort = resolve_effort(a, report)
    return {
        "date": athlete_day(a.started_at).isoformat(),
        "sport": a.sport_type.value,
        # What the session was: the athlete's own name for a self-report (an
        # `other` session is named only here), Garmin's for a synced one (BH-14).
        "title": a.title,
        "minutes": a.duration_minutes,
        "km": a.distance_km,
        "load": a.load_score,
        "tier": a.data_tier,
        "intervals": a.interval_summary,
        # Subjective context exists — read activity_detail for the words.
        "has_notes": bool(a.athlete_notes) or bool(report is not None and report.notes),
        "rpe": effort.rpe,
        "rpe_source": effort.rpe_source,
        # Carried on the LIST row, not just the detail, because a sensor
        # difference only bites when sessions are compared (gap 8). The detail
        # pops this and serves the richer `hr_provenance` instead.
        "hr_source": a.hr_source,
        "has_hr": a.avg_hr is not None or bool((strap := strap_hr_of(a.strap_hr)) and strap.measured_s),
    }


def _percent(fraction: float | None) -> float | None:
    """A comparator fraction as the percent its ``_pct`` name says (0.05 → 5.0), at one
    decimal: the rule ``execution`` applies to every report it serves."""
    return None if fraction is None else round(fraction * 100.0, 1)


def interval_adherence_view(comparison: dict | None) -> dict | None:
    """A comparator result (``adherence.adherence_to_dict``) with its deltas in percent, as named.

    The comparator states ``(actual − planned) / planned`` under ``_pct`` names, so the
    detail used to serve 0.05 for a rep 5 % over target beside ``week_review(detail)``'s
    5.0 for the same rep (BH-21). A copy: the comparison handed in is never rewritten.
    """
    if not isinstance(comparison, dict):
        return comparison
    view = copy.deepcopy(comparison)
    for bout in view.get("bout_comparisons") or []:
        if isinstance(bout, dict):
            for key in _ADHERENCE_DELTAS:
                if key in bout:
                    bout[key] = _percent(bout[key])
    for one_set in view.get("sets") or []:
        if isinstance(one_set, dict):
            for key in _ADHERENCE_SET_DELTAS:
                if key in one_set:
                    one_set[key] = _percent(one_set[key])
    return view


class ActivityListRow(BaseModel):
    """One row in the recent-activities list (domain result)."""

    model_config = ConfigDict(extra="forbid")

    # The durable handle (RawActivity.provider_activity_id) — what every write
    # verb takes. Required, not optional: a list row that cannot say which
    # activity it is is the defect this field exists to close.
    activity_key: str
    date: str
    # The start on the athlete's clock, HH:MM; None for a self-report given no clock time,
    # stored at a noon placeholder (``activity_clock.untimed``).
    start: str | None = None
    sport: str
    title: str | None = None
    # The planned session this activity completes, by the completion rule (D263): a stored link
    # or the same-day inference, as week_review reads it; None when it completes none.
    session_id: str | None = None
    minutes: int | None = None
    km: float | None = None
    load: float | None = None
    tier: str
    intervals: str | None = None
    has_notes: bool = False
    # 1-10. A float: the watch's rating is stored × 10, and the record's and the
    # log's are whole, so a value is whole in practice but not by type.
    rpe: float | None = None
    rpe_source: EffortSource | None = None
    hr_source: HrSource | None = None
    has_hr: bool = False
    # The activity_key of the row this one may be counted twice with: a self-report and a
    # watch recording of its sport that both stand (``sync_health.kept_overlaps``, which
    # sync_status's MANUAL_OVERLAP_KEPT reads); comma-joined when there are more.
    may_double_count: str | None = None


def hr_sensor_note(rows: list[ActivityListRow]) -> str | None:
    """The one-line sensor summary for a LIST of activities, or None if silent.

    A single activity's provenance is nearly useless; the failure this exists to
    prevent is a cross-session one — a drift figure on one run read against a
    baseline of runs recorded on a different sensor, or on no known sensor at
    all. Only rows carrying HR count: a strength session without HR is not a
    provenance gap.
    """
    return hr_source_mix(row.hr_source for row in rows if row.has_hr)


def list_recent_activities(
    session: Session,
    limit: int,
    *,
    since: dt.date | None = None,
    until: dt.date | None = None,
    sport: SportType | str | None = None,
    title: str | None = None,
) -> list[ActivityListRow]:
    """Most-recent-first list of activities, capped at ``limit``.

    Joined to the raw row for ``activity_key`` — an inner join on a non-nullable
    FK, so it is still ONE query and still returns every result row. The dashboard
    index (``/api/activities``) has always projected the key this way; the agent
    list was the surface that did not, and that is what left a coach holding a
    transient id no write verb accepts.

    The filters narrow that one query, before ``limit`` (the toolkit evaluation's gap:
    with ``limit`` alone, finding a session from August meant pulling every row since):
    ``since`` and ``until`` are days on the ATHLETE'S calendar, inclusive, the days the
    ``date`` column prints, bound as the UTC instants that open and close them
    (``utc_bounds_for_local_days``, each day with its own offset); ``sport`` is a sport
    word; ``title`` a case-insensitive part of the title, its ``%`` and ``_`` matched as
    written (``icontains`` with ``autoescape``). A row without a title never matches one.

    The page's post-session records come in ONE more query, whatever the page size:
    a read per row is the launch slowness of #154 again. So do the pairs that may be one
    session counted twice (:func:`_double_count_partners`): one read, two when the page's
    days hold a self-report; and the session each row completes (:func:`completed_sessions`):
    one plan read and one activity read over the ISO weeks the page touches. Each row's start
    comes off the raw row in the page's own query: ``raw_data.start_time`` and the provider,
    which ``activity_clock.untimed`` reads as no clock time.
    """
    from traen.interactions.session_report import reports_by_raw_id

    query = select(
        ActivityResult, RawActivity.provider_activity_id, RawActivity.provider,
        RawActivity.raw_data["start_time"].as_string(),
    ).join(RawActivity, ActivityResult.raw_activity_id == RawActivity.id)
    if since is not None:
        query = query.where(ActivityResult.started_at >= utc_bounds_for_local_days(since, since)[0])
    if until is not None:
        query = query.where(ActivityResult.started_at <= utc_bounds_for_local_days(until, until)[1])
    if sport is not None:
        query = query.where(ActivityResult.sport_type == SportType(sport))
    if title and title.strip():
        query = query.where(ActivityResult.title.icontains(title.strip(), autoescape=True))
    rows = session.execute(
        query.order_by(ActivityResult.started_at.desc(), ActivityResult.id.desc()).limit(limit)
    ).all()
    activities = [row[0] for row in rows]
    reports = reports_by_raw_id(session, [a.raw_activity_id for a in activities]) if rows else {}
    partners = _double_count_partners(session, [a.started_at for a in activities])
    completed = completed_sessions(session, activities)
    return [
        ActivityListRow(
            **_row_dict(a, reports.get(a.raw_activity_id)), activity_key=key, may_double_count=partners.get(key),
            start=None if untimed(provider, start_time) else athlete_local(a.started_at).strftime("%H:%M"),
            session_id=completed.get(a.id),
        )
        for a, key, provider, start_time in rows
    ]


def completed_sessions(session: Session, activities: list[ActivityResult]) -> dict:
    """``{analytics id -> the s_ id of the planned session it completes}`` over a page of activities: the
    completion rule (D263) handed one ISO week at a time, as the week summary hands it
    (``week.week_completions``), so a row names the session ``week_review`` and ``activity_detail`` name, a
    stale link across a week's edge included. Reads the plan of the ISO weeks the page touches in one read
    (``match_source.prescribed_sessions_of_weeks``) and every activity of the weeks that hold a session in
    one more, the rule's columns only, so the cost follows the page and not the span it covers; the rule
    then reads the standing commitments for a week with an activity left to infer, and the raw rows on a
    full tie (``traen.plan.completion``)."""
    from sqlalchemy import or_
    from sqlalchemy.orm import load_only

    from traen.analytics.week import week_completions
    from traen.plan.completion import RULE_COLUMNS
    from traen.plan.dates import iso_week_of, week_span
    from traen.plan.match_source import prescribed_sessions_of_weeks

    zone = athlete_zone()
    touched = {iso_week_of(athlete_day(a.started_at, zone)) for a in activities}
    planned = {week: dicts for week, dicts in prescribed_sessions_of_weeks(session, touched).items() if dicts}
    if not planned:
        return {}
    spans = {week: week_span(week) for week in planned}
    windows = [utc_bounds_for_local_days(monday, sunday, zone) for monday, sunday in spans.values()]
    week_rows: dict[str, list[ActivityResult]] = {}
    for a in session.execute(
        select(ActivityResult)
        .where(or_(*(ActivityResult.started_at.between(lo, hi) for lo, hi in windows)))
        .options(load_only(*RULE_COLUMNS))
        .order_by(ActivityResult.started_at)
    ).scalars():
        week_rows.setdefault(iso_week_of(athlete_day(a.started_at, zone)), []).append(a)
    return {
        completion.activity.id: session_id
        for week, dicts in planned.items()
        for session_id, completion in week_completions(session, dicts, spans[week][0], week_rows.get(week, [])).items()
    }


def _double_count_partners(session: Session, started: list) -> dict[str, str]:
    """Per activity_key on the page, the key(s) of the row it may be counted twice with: the
    pairs ``sync_status``'s MANUAL_OVERLAP_KEPT names (``sync_health.kept_overlaps``), read
    over the page's own days, a self-report's and its recording's rows each naming the other."""
    from traen.analytics.sync_health import kept_overlaps

    if not started:
        return {}
    days = [athlete_day(instant) for instant in started]
    found: dict[str, set[str]] = {}
    for pair in kept_overlaps(session, start=min(days), end=max(days)):
        found.setdefault(pair.report_key, set()).add(pair.recording_key)
        found.setdefault(pair.recording_key, set()).add(pair.report_key)
    return {key: ",".join(sorted(others)) for key, others in found.items()}


def find_activity_by_prefix(session: Session, id_prefix: str) -> ActivityResult | None:
    """The single activity whose id starts with ``id_prefix``; None if not
    exactly one matches (absent OR ambiguous).

    Matched in SQL on the id's canonical dashed text — the form ``str(uuid)``
    and every id this surface publishes use — so an 8-char prefix from
    ``recent_activities`` and a full dashed id both resolve. This used to load
    the athlete's ENTIRE activity history (every blob column) and prefix-match
    in Python on every ``activity_detail`` call: 2 170 rows for one lookup."""
    prefix = id_prefix.strip().lower()
    if not prefix:
        return None
    candidates = (
        session.execute(
            select(ActivityResult)
            .where(cast(ActivityResult.id, String).like(f"{prefix}%"))
            .limit(2)
        )
        .scalars()
        .all()
    )
    return candidates[0] if len(candidates) == 1 else None


def _raw_ids_for_key(session: Session, key: str) -> list:
    """Raw-activity ids carrying this exact provider key (at most two fetched).

    Uniqueness is ``(athlete_id, provider, provider_activity_id)``, so two
    PROVIDERS could in principle mint the same string for one athlete. Two rows
    is therefore possible by schema even though it is not by construction
    (``man_…`` never collides with a Garmin id), and every caller here refuses
    rather than picks.
    """
    return (
        session.execute(
            select(RawActivity.id)
            .where(RawActivity.provider_activity_id == key)
            .limit(2)
        )
        .scalars()
        .all()
    )


def resolve_activity(session: Session, handle: str) -> ActivityResult | None:
    """The activity one HANDLE names — durable key first, id prefix second.

    The single entry point for every tool that identifies an activity
    (``activity_detail``, ``test_review``, ``declare_threshold``, the CLI), so no
    caller has to know which of the two identities it was handed. Order is a
    contract, not a heuristic:

    1. An exact ``RawActivity.provider_activity_id`` — the durable key the reads
       publish and the write verbs take. A key the archive KNOWS never falls
       through to a prefix match: an absent result then means "this activity has
       no analytics row" (superseded self-report, or not yet transformed), which
       is a different answer from "unknown handle" and must not be repaired by
       guessing in the other id space.
    2. Otherwise an ``ActivityResult`` id or unique prefix
       (:func:`find_activity_by_prefix`) — the transient id, still resolvable
       because a human pastes one that a log or an older read printed.

    Ambiguity is refused at both tiers, and neither tier can reach outside the
    caller's RLS scope. Collisions between the two spaces are not a live concern:
    a manual key starts ``man_`` (not hex) and a Garmin id is 10+ digits, while a
    uuid's ninth character is always ``-``.

    A handle of neither shape (``is_activity_key``, which an id prefix also fits) names
    nothing and is never sent to Postgres, which refuses a NUL byte in text as an error.
    """
    key = handle.strip()
    if not is_activity_key(key):
        return None
    ids = _raw_ids_for_key(session, key)
    if ids:
        if len(ids) > 1:
            return None
        # One result per raw (`uq_activity_result_raw_activity`, #145) — the
        # "newest wins" this used to apply over the unlocked transform's pairs
        # has nothing left to choose between.
        return session.execute(
            select(ActivityResult).where(ActivityResult.raw_activity_id == ids[0])
        ).scalar_one_or_none()
    return find_activity_by_prefix(session, key)


def _raw_of(session: Session, a: ActivityResult) -> RawActivity | None:
    return session.get(RawActivity, a.raw_activity_id)


def activity_key_for(session: Session, a: ActivityResult) -> str | None:
    """The durable ``activity_key`` of one analytics row — the reverse of
    :func:`resolve_activity`, for a surface holding the row and not the handle."""
    raw = _raw_of(session, a)
    return raw.provider_activity_id if raw is not None else None


def _swim_load_note(a: ActivityResult) -> str:
    """A swim's load note. Flat only where the stored row is: the duration basis, and no less
    than the rule gives the shortest time that rounds to its minutes. The minutes counted are
    the load's own, since the clock's and a described swim's are not stored."""
    rule = f"a swim's load is by rule a flat {SWIM_TSS_PER_HOUR:g} per hour"
    least = swim_load(max(0.0, (a.duration_minutes or 0) - 0.5) * 60.0)
    if a.load_basis != LoadBasis.DURATION or a.load_score < least - 0.05:
        return f"{rule} of its full time, and this row was scored before that rule; retransform pending"
    counted = f"{a.load_score / SWIM_TSS_PER_HOUR * 60.0:.0f} min counted"
    if a.data_tier == "manual":
        how = "as logged or described, rests and pauses included"
    else:
        how = "the full clock, pauses included"
    return f"{rule}, a duration and not a measured intensity; {counted}: {how}"


def load_basis_note(a: ActivityResult) -> str | None:
    """The one thing the basis alone cannot say about this row's load, or None.

    Derived at read time from stored columns, never guessed: a NULL basis is a
    row transformed before the column existed; a run on the `pace` basis with
    `avg_grade_adjusted_speed_ms` stored read that figure (the branch is
    deterministic — the column beside it is what it used); `duration` is a flat
    constant, every swim's by rule (``traen/swim_load.py``) and a fallback for any
    other session; a `css` swim is a row stored on the retired pace rule, waiting
    for a retransform, and so is a swim on any other basis or on less than the rule gives
    its own minutes. Every other basis says all there is to say.
    """
    if a.load_score is None:
        return None
    if a.load_basis is None:
        return "load basis not derived — transformed before load_basis existed; retransform pending"
    if a.sport_type == SportType.SWIM and a.load_basis != LoadBasis.CSS:
        return _swim_load_note(a)
    if a.load_basis == LoadBasis.DURATION:
        return "duration fallback — a flat per-hour constant, not a measured intensity"
    if a.load_basis == LoadBasis.PACE and a.sport_type == SportType.RUN and a.avg_grade_adjusted_speed_ms:
        return "pace load read Garmin's grade-adjusted speed (avg_grade_adjusted_speed_ms), not average speed"
    if a.load_basis == LoadBasis.POWER_CURVE:
        return (
            "NP over an FTP estimated in hindsight from the all-out efforts nearest that day (0.95 x the power curve's "
            "20 minutes), not a tested threshold; intensity_ratio and the zones are on the threshold of the day"
        )
    if a.load_basis == LoadBasis.CSS:
        return (
            "css: a swim scored on its pace, the rule before the flat rate on its full time; "
            "retransform pending"
        )
    return None


def _matched_report(session: Session, a: ActivityResult) -> SessionExecutionReport | None:
    """The summary report of the planned session its week's matching gives the activity
    (``execution.build_activity_execution_report``: the completion rule, D263, as ``week_review``
    reads it), on that day's anchors and no clock; None when no session matched it."""
    from traen.analytics.execution import build_activity_execution_report

    return build_activity_execution_report(session, a, as_of=athlete_day(a.started_at), summary_only=True)


def _matched_comparison(a: ActivityResult, report: SessionExecutionReport | None) -> dict | None:
    """The activity's adherence to its matched session (``report``, :func:`_matched_report`),
    recomputed against the current plan on that day's anchors: the comparison its session report
    carries, as the activity page and ``week_review`` show it. None when no session matched it.
    Never the column the sync stored, which compared it with whichever session it linked then: an
    inferred match has none, and a replaced session's lingers. None too where the sync stored none
    and the live comparison does not apply (a self-report, a steady plan matched on read): the
    detail serves what the stored copy would have held, and a live ``no_interval_analysis`` says
    nothing the absence does not."""
    comparison = report.comparison if report is not None else None
    if a.interval_adherence is None and not (comparison or {}).get("applicable"):
        return None
    return comparison


def _planned_session(report: SessionExecutionReport | None) -> dict | None:
    """The planned session the activity completed, from its summary report (:func:`_matched_report`,
    WORKLOG D276): the session's id, day, title and purpose, its ``status`` (the status ladder's own
    word: completed, partial or modified), and the planned-vs-done ``deltas`` and ``flags`` the report
    computed. The comparator's score and verdict are the detail's ``interval_adherence``, said once
    there. Facts the report holds, no word of its own; None when no session matched."""
    if report is None:
        return None
    view = {
        "session_id": report.session_id,
        "date": report.date.isoformat(),
        "title": report.title,
        "purpose": report.purpose,
        "status": report.status.value,
        "deltas": [d.model_dump(mode="json", exclude_none=True) for d in report.deltas],
        "flags": report.flags,
    }
    return {key: value for key, value in view.items() if value not in (None, [])}


def _strength_sets(session: Session, a: ActivityResult, report: SessionExecutionReport | None) -> list[dict] | None:
    """The strength log, each set as it was done (``strength_execution.set_as_done``) with ``from_plan`` on one
    whose numbers its planned set gave; None without a log."""
    if not a.strength_sets:
        return None
    _, planned = (None, None) if report is None else (
        sessions_by_id(session, [report.session_id]).get(report.session_id, (None, None)))
    return [
        row.done.model_dump(mode="json") | ({"from_plan": True} if row.from_plan else {})
        for row in logged_sets(planned, a.strength_sets)
    ]


def activity_detail_view(a: ActivityResult, session: Session) -> dict:
    """The full computed-metrics `--json` / MCP envelope for one activity."""
    from traen.analytics.efficiency import internal_load
    from traen.interactions.session_report import build_view, reports_by_raw_id

    # Joined on raw_activity_id, never on a.id — the result row is re-minted by
    # every transform, the raw row is not.
    report = reports_by_raw_id(session, [a.raw_activity_id]).get(a.raw_activity_id)
    load = internal_load(a, report)
    effort = resolve_effort(a, report)
    # Gap 13: the activity TYPE (indoor/virtual/pool) lives on the raw row and
    # is read from it through `NOT_OUTDOOR_TYPE_KEYS`. `conditions` on
    # ActivityResult is written from that same set since 2026-09-02 (every
    # NOT_OUTDOOR key stores `{"indoor": true}`), but a row transformed before
    # then keeps the old sparse value — two type keys, nothing for the 555
    # virtual rides — until a `db retransform`, so the raw row stays the source.
    from traen.db.scoped import activity_provenance_by_raw_id

    provenance = activity_provenance_by_raw_id(session, [a.raw_activity_id]).get(
        a.raw_activity_id
    )
    # Loaded once and reused by the session-report view below (it used to be
    # fetched only there, which is why the key was reachable ONLY on an activity
    # that already had a record — a fresh session could not be reported on at
    # all). The FK is non-nullable, so this is a hit unless the row was deleted
    # under the read.
    raw = _raw_of(session, a)
    matched = _matched_report(session, a)
    # The durable handle leads, ahead of the shared list keys, and is
    # unconditional. `record_session_report` and `delete_logged_activity` both
    # take exactly this value; `id` below is the analytics row, which no write
    # verb accepts and the tool never publishes (`published_detail`). The planned
    # session it completed follows the identity, ahead of the device facts (D276).
    detail = {"activity_key": raw.provider_activity_id if raw is not None else None} | _row_dict(a, report) | {
        "planned_session": _planned_session(matched),
        "id": str(a.id),
        "avg_hr": a.avg_hr,
        "max_hr": a.max_hr,
        # Which sensor produced the HR, and what that licenses (gap 8). The bare
        # enum was already here and was not enough: it made the reader supply the
        # sports science, and — because the MCP layer strips None — it VANISHED on
        # the 99 % of rows that predate FIT device parsing, so "nobody looked" was
        # indistinguishable from "not applicable". The judgement is never None.
        "hr_provenance": (
            prov.model_dump(mode="json", exclude_none=True)
            if (prov := hr_provenance(
                a.hr_source, has_hr=a.avg_hr is not None, strap=strap_hr_of(a.strap_hr))) is not None
            else None
        ),
        "avg_power": a.avg_power,
        "weighted_power": a.weighted_power,
        # Which model produced `load` (a LoadBasis value; None = not derived
        # yet), and the one detail the basis alone cannot say (audit §2.4).
        "load_basis": a.load_basis.value if a.load_basis else None,
        "load_basis_note": load_basis_note(a),
        # A run's HR load beside its pace-first load (session stimulus W3b, D3), and
        # the reading of the two against each other: reported, never averaged. The
        # trail type lives on the raw row, the same source the conditions read.
        "hr_load_score": a.hr_load_score,
        # Which HR formula produced the HR figure (W3f, D6): the published TRIMP on
        # the observed HRmax, or today's LTHR variant (HrLoadModel). None = no HR figure.
        "hr_load_model": a.hr_load_model.value if a.hr_load_model else None,
        "run_load_gap": (
            gap.model_dump(mode="json")
            if (
                gap := run_load_gap(
                    sport_type=a.sport_type,
                    load_basis=a.load_basis,
                    load_score=a.load_score,
                    hr_load_score=a.hr_load_score,
                    trail=raw is not None and raw.provider == "garmin" and is_trail_run(raw.raw_data),
                )
            )
            is not None
            else None
        ),
        "intensity_ratio": a.intensity_ratio,
        "zone_distribution": a.zone_distribution,
        "power_zone_distribution": a.power_zone_distribution,
        "interval_analysis": a.interval_analysis,
        "interval_adherence": interval_adherence_view(_matched_comparison(a, matched)),
        "anomalies": a.anomalies,
        # Bidirectional efficiency signals: stored decoupling, sport-specific
        # EF, and RPE-vs-output. The decoupling column holds speed-per-beat drift
        # on a run and Pw:Hr drift on a ride (audit 2.10), read through
        # `decoupling_pct` (an older run's figure converted), so its basis travels
        # beside the number — and a ride figure with no basis is a pre-change
        # whole-session HR:speed value, which `decoupling_basis` refuses to
        # label Pw:Hr.
        "hr_pace_decoupling": decoupling_pct(a),
        "decoupling_basis": decoupling_basis(a),
        "efficiency": session_efficiency(a, report, provenance).agent_view() or None,
        # The athlete's own words and effort rating — the highest-value
        # subjective fields on the record for a coaching read. `rpe` (1-10) and
        # `feel` (1-5) are resolved with their source (OD-1); `watch_rpe` is the
        # watch's own rating when the athlete's differs from it.
        "rpe": effort.rpe,
        "rpe_source": effort.rpe_source,
        "watch_rpe": effort.watch_rpe,
        "feel": effort.feel,
        "feel_source": effort.feel_source,
        "athlete_notes": a.athlete_notes,
        "strength_sets": _strength_sets(session, a, matched),
        "shoe": _run_shoe(session, a, raw),
        # The post-session record (gap 9), and the internal load derived from
        # it. `session_rpe_load` is reported BESIDE `load_score` and is not
        # comparable with it — different scale, different construct — which is
        # why it always travels with the statement that says so.
        "session_report": (
            build_view(session, raw, report).agent_view()
            if report is not None and raw is not None else None
        ),
        "internal_load": (
            load.model_dump() | {"statement": load.statement} if load is not None else None
        ),
        **{name: getattr(a, name) for name in RICH_FIELDS if name not in _RAW_RATING_FIELDS},
    }
    if athlete_flagged(a.anomalies):
        # The flag in words with its reason, never as its bare code (WP34 wording rule 1): every count of
        # flagged recordings left out points here.
        from traen.analytics.flagged_recording import flag_reason, flagged_detail
        from traen.analytics.threshold_state.declare import declarations_from_recording

        raw = session.get(RawActivity, a.raw_activity_id)
        declared = [
            f"{row.anchor} {row.display}, declared on {row.source_date.isoformat()}"
            for row in (declarations_from_recording(session, raw.provider_activity_id) if raw is not None else [])
        ]
        detail["anomalies"] = [code for code in a.anomalies if code != ATHLETE_FLAGGED] or None
        detail["flagged"] = flagged_detail(flag_reason(session, a), declared)
    detail.pop("has_notes", None)  # detail carries the notes themselves
    detail.pop("has_hr", None)  # detail carries avg_hr itself
    detail.pop("hr_source", None)  # superseded by hr_provenance above
    # The laps themselves. `interval_analysis` is a DERIVED view — bouts the
    # detector managed to group — and on a pool swim it routinely disagrees with
    # the laps, because it reads the per-second stream while the laps come off
    # the watch's own length counting. Serving only the derivation left an agent
    # unable to see the session that was actually swum, or to notice that the
    # two disagreed. The dashboard has always rendered these; only the agent
    # surface was blind.
    splits = (
        session.execute(
            select(ActivitySplit)
            .where(ActivitySplit.activity_result_id == a.id)
            .order_by(ActivitySplit.split_order)
        )
        .scalars()
        .all()
    )
    detail["splits"] = [
        {
            field: value
            for field in _SPLIT_FIELDS
            if (value := getattr(split, field)) is not None
        }
        for split in lap_splits(splits)
    ]
    # A lap pace is a bare "m:ss", so its unit travels beside it, once per payload.
    detail["pace_unit"] = PACE_UNIT if any("avg_pace" in lap for lap in detail["splits"]) else None
    # The pool lengths (#319): one row per FIT `length`, laps excluded above.
    # `length` is a traversal of the pool, `length_idle` a rest at the wall —
    # the rest rows are what make a rep addressable on the 398-of-409 swims
    # whose one lap says nothing. Empty on every other sport.
    detail["lengths"] = [
        {
            field: value
            for field in _LENGTH_FIELDS
            if (value := getattr(split, field)) is not None
        }
        for split in length_splits(splits)
    ]
    stream = (
        session.execute(
            select(ActivityStream).where(ActivityStream.activity_result_id == a.id)
        )
        .scalars()
        .one_or_none()
    )
    if stream is not None:
        read = read_stream(stream, hr_source=a.hr_source)
        # The coverage block IS the stream metadata: which channels this row
        # carries, which were derived at read, which it does not carry (#319).
        # "power: not_carried" is a statement; a missing key would be silence.
        detail["stream"] = read.coverage.model_dump(mode="json")
        # What the drift number could not see (gap 8). Only worth saying when
        # there IS a drift number to qualify — a caveat on an absent metric is
        # noise — and only on a run's speed basis: a ride's Pw:Hr already has
        # the terrain in the power. With the derived grade channel this is a
        # per-half MEASUREMENT; without it, a within-activity share (never
        # metres — the channel's summed deltas disagree with the stored
        # elevation columns by a per-athlete factor).
        if decoupling_basis(a) == "speed_hr":
            channels = read.payload.channels
            ctx = grade_context(channels.get("altitude"), channels.get("grade"))
            detail["grade_context"] = ctx.model_dump(mode="json") if ctx else None
        else:
            detail["grade_context"] = None
    else:
        detail["stream"] = None
        detail["grade_context"] = None
    return detail


def _run_shoe(session: Session, a: ActivityResult, raw: RawActivity | None) -> dict | None:
    """A run's shoe as ``traen.shoes.store.run_shoes`` derives it (WORKLOG D244): its name, kind and where it came
    from (``athlete``, ``session_athlete``, or ``session_job``, traen's pick the athlete has not confirmed), and its
    retirement day when retired; None for no shoe and on other sports."""
    if a.sport_type != SportType.RUN or raw is None:
        return None
    from traen.db.shoe_models import Shoe
    from traen.shoes.store import run_shoes

    run = next((r for r in run_shoes(session, keys=[raw.provider_activity_id]) if r.provider == raw.provider), None)
    if run is None or run.shoe_id is None or run.source is None:
        return None
    shoe = session.get(Shoe, run.shoe_id)
    if shoe is None:
        return None
    return {"name": shoe.name, "type": shoe.shoe_type.value, "source": run.source.value} | (
        {"retired_on": athlete_day(shoe.retired_at).isoformat()} if shoe.retired_at is not None else {})


def published_detail(detail: dict) -> dict:
    """:func:`activity_detail_view`'s envelope as the ``activity_detail`` tool publishes it:
    one handle and one load. The analytics row's uuid and Garmin's own load and zone splits
    are left out (``_UNPUBLISHED_DETAIL_FIELDS``), and Garmin's training effect is gathered
    under ``garmin_training_effect``, where its first field stood. A copy; ``detail`` is
    unchanged."""
    effect = {
        label: detail[column] for column, label in _GARMIN_TRAINING_EFFECT.items() if detail.get(column) is not None
    }
    published: dict = {}
    for key, value in detail.items():
        if key in _UNPUBLISHED_DETAIL_FIELDS:
            continue
        if key in _GARMIN_TRAINING_EFFECT:
            if effect and "garmin_training_effect" not in published:
                published["garmin_training_effect"] = effect
            continue
        published[key] = value
    return published
