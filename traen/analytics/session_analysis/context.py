"""The analyst's first and cheapest call — ``session_context`` (#320).

Everything around one executed session that already exists as a stored row or
a read, composed with provenance in the ``BriefProvenance`` shape
(#307's grammar: which read, which revision, as of which athlete day) and
nothing computed that could be called a judgment. Bounded on purpose: no full
stream — the arrays and their statistics are other reads' — and the newest
three comparable sessions only (``comparables``, filled from
``session_history`` since #321). What it does not carry is stated in
``not_carried``.

The MCP pivot cut it to what survives the dropped stores: the season plan's
block, the standing commitments, the stored session assessments and the
answers to questions asked about the activity are gone, the planned session
carries its own revision (weeks left the tool surface), and the activity
section is the row's identity, load and conditions — its device facts are
``activity_detail``'s. The conditions are the environment resolver's, as each
comparable's are (``history.conditions_of``), never the stored
``ActivityResult.conditions`` column gap 13 retired as a read.

Clock-free for its arguments: ``as_of`` is the day the tool pinned when it
read, and every section is a projection of stored rows for that day, so the
same read tomorrow is the same result until a row changes.

The wellness section holds the overnight readings (``wellness_view.OVERNIGHT_METRICS``:
HRV, resting HR, sleep duration) of the session's day, ``morning_of``, and of the day
after, ``morning_after``, each night against its chronic median (WORKLOG D234). Garmin's
composites are the ``wellness`` tool's, when named: its sleep score folds in HRV and is
unvalidated (E-S216), and stress and Body Battery low are whole-day aggregates of the
calendar day, the session and its evening included, so a "morning" carried the trough
the session itself caused (BH-54). Start times are on the athlete's clock with their
offset (``athlete_local``): the naive UTC clock face read as local time (BH-38).

Beside each morning, the evening before's last finish (``evening_finish.evening_before``:
sport, workout type, minutes, end) and that night's habitual sleep onset, always, since
how late a session ended moves the night's readings (E-S220); and the recorded illnesses
of the 28 days to the session's day, the brief's window (:data:`ILLNESS_WINDOW_DAYS`),
each by id and days, with, when it closed before that day, the days from its last day
and the activities on the days between, whole days as the brief's ``latest`` counts them,
so no clock time is read and an untimed log's noon placeholder never decides. On the
read-only role, which cannot read the plan store, the list is empty, ``illnesses_note``
says illness was not read and the onset counts every night (WORKLOG D237). Facts only.

A self-report or import given no clock time is stored at a noon placeholder
(``activity_clock.untimed``): its ``started_at``, the activity's or another of the day's,
is left out (WORKLOG D237).

What was planned sits beside what was done (WORKLOG D275): the matched session's whole
prescription, verbatim (a strength session's blocks and program, an ``other`` session's
activity type, effort and minutes, every sport's description and fuelling dose); where it
prescribes fuelling and the post-session record holds an intake, the dose is that record's
fuelling block's first entry, ``prescribed``, as ``week_review(detail)`` lays it beside
``recorded``, the record's duration band kept as it is there; and the ratings the record does
not hold, each with its source (``efficiency.effort_beyond_record``, week_review(detail)'s
``report`` rule).
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Iterable

from sqlalchemy import select
from sqlalchemy.orm import Session

from traen.analytics.activity_clock import has_clock_time, raw_clocks, untimed
from traen.analytics.activity_history import activities_between, activities_on_days
from traen.analytics.efficiency import effort_beyond_record
from traen.analytics.evening_finish import evening_before
from traen.analytics.flagged_recording import flagged_count_sentence
from traen.analytics.session_analysis.history import CONTEXT_COMPARABLES, HISTORY_MONTHS, build_history, conditions_of
from traen.analytics.session_analysis.subject import SessionSubject
from traen.analytics.wellness_view import (
    ILL_NOTE,
    OVERNIGHT_METRICS,
    WellnessResult,
    context_days,
    get_wellness_view,
)
from traen.db.interactions_models import SessionComment
from traen.db.models import ActivityResult, RawActivity, WellnessMetric
from traen.interactions.session_report import build_view, reports_by_raw_id
from traen.plan.dates import week_monday, weekday_name
from traen.plan.items_read import IllnessWindow
from traen.schemas.plan_vocabulary import is_key_session
from traen.schemas.session_analysis import (
    BriefProvenance,
    ContextActivity,
    ContextAthleteWords,
    ContextComment,
    ContextComparables,
    ContextDay,
    ContextEvening,
    ContextIllness,
    ContextOtherActivity,
    ContextOtherSession,
    ContextPlanned,
    ContextPriorLoad,
    ContextWellness,
    ContextWellnessDay,
    SessionContext,
    SportLoad,
    WellnessMetricValue,
)
from traen.timezone import athlete_local, naive_utc, utc_bounds_for_local_days

__all__ = ["NOT_CARRIED", "PRIOR_LOAD_HOURS", "build_context"]

#: The recorded illnesses named are those in the 28 days to the session's day: the dose's
#: and the brief's window (``traen.coach.dose.STATE_DAYS``), one window for both reads.
ILLNESS_WINDOW_DAYS = 28

#: The trailing window of executed load the context carries — three days, the
#: span over which one hard session still shapes the next (the load-management
#: skill's own acute horizon); a longer view is ``training_load``'s.
PRIOR_LOAD_HOURS = 72

#: What the context leaves to other reads — stated in the result, so an
#: analyst never reads "not in the context" as "does not exist". Only published
#: tools are named (the MCP pivot): a pointer to a tool the caller cannot call is
#: worse than none.
NOT_CARRIED: tuple[str, ...] = (
    "the segment map and the plan's alignment to the reps (session_structure)",
    "the execution report: a status of partial or modified, planned-vs-done deltas and zones, each rep planned "
    "beside done; read with detail=true (week_review)",
    "the stream's statistics per segment (session_stats); only the coverage block is here",
    "the device facts: HR, power, zones, laps, intervals, efficiency, sensor and RPE (activity_detail)",
    "CTL/ATL/TSB and the longer load history (training_load); prior_load here is a sum of stored load scores",
    "the wellness baselines beyond the two mornings' overnight readings, and Garmin's scores (wellness)",
    "comparable sessions beyond the newest three in comparables",
)


def _prov(kind: str, ref: str, as_of: dt.date, note: str | None = None) -> BriefProvenance:
    return BriefProvenance(kind=kind, ref=ref, as_of=as_of, note=note)


def _activity_section(subject: SessionSubject, as_of: dt.date) -> ContextActivity:
    a = subject.activity
    return ContextActivity(
        activity_key=subject.activity_key,
        flagged=subject.flagged_note,
        date=subject.day.isoformat(),
        started_at=None if untimed(subject.raw.provider, (subject.raw.raw_data or {}).get("start_time"))
        else athlete_local(a.started_at).isoformat(),
        sport=a.sport_type.value,
        title=a.title,
        minutes=int(a.duration_minutes),
        distance_km=round(a.distance_km, 2) if a.distance_km is not None else None,
        load=a.load_score,
        load_basis=a.load_basis.value if a.load_basis else None,
        conditions=conditions_of(a, subject.raw),
        provenance=[
            _prov("activities", f"activity_results:{subject.activity_key}", as_of),
            _prov("activity_stream", f"activity_streams:{subject.activity_key}", as_of, subject.coverage.statement),
        ],
    )


def _week_span(iso_week: str) -> str:
    """The week's dates, as the plan reads take them: ``monday..sunday``."""
    monday = week_monday(iso_week)
    return f"{monday.isoformat()}..{(monday + dt.timedelta(days=6)).isoformat()}"


def _planned_section(
    subject: SessionSubject, as_of: dt.date
) -> tuple[ContextPlanned | None, str | None, BriefProvenance | None]:
    entry, planned = subject.entry, subject.planned
    if entry is None:
        summary = subject.summary
        sessions = summary.planned.sessions if summary is not None and summary.planned is not None else []
        span = _week_span(subject.iso_week)
        if not sessions:
            return None, f"nothing was planned in the week {span}, so no planned session matched this activity", None
        note = (
            "no planned session matched this activity (by sport, day and fit): it is unplanned; any other "
            "session planned that day is under day.other_planned"
        )
        return None, note, _prov("plan_week", span, as_of, "the week's planned sessions; none matched this activity")
    inferred = " (inferred on read)" if entry.match_inferred else ""
    if planned is None:
        prov = _prov("plan_week", entry.id, as_of, "the match is week_review's claim resolution" + inferred)
        return None, f"the session {entry.id} is not stored", prov
    ref = f"{planned.id}@{subject.session_revision}" if subject.session_revision is not None else entry.id
    prov = _prov("plan_week", ref, as_of, "the matched session; the match is week_review's claim resolution" + inferred)
    dump = planned.prescription.model_dump(mode="json", exclude_none=True)
    info = dump.get("general_info") or {}
    return ContextPlanned(
        session_id=entry.id,
        iso_week=subject.iso_week,
        session_revision=subject.session_revision,
        day=planned.day,
        date=entry.date.isoformat(),
        title=planned.title,
        purpose=planned.purpose,
        sport=planned.sport,
        workout_type=info.get("workout_type"),
        difficulty=info.get("difficulty"),
        key=is_key_session(planned.sport, info),
        estimated_minutes=entry.duration_minutes,
        match_inferred=entry.match_inferred,
        prescription=dump,
        provenance=[prov],
    ), None, prov


def _keys_by_result_id(session: Session, ids: list[str]) -> dict[str, str]:
    if not ids:
        return {}
    rows = session.execute(
        select(ActivityResult.id, RawActivity.provider_activity_id)
        .join(RawActivity, ActivityResult.raw_activity_id == RawActivity.id)
        .where(ActivityResult.id.in_(ids))
    ).all()
    return {str(rid): key for rid, key in rows}


def _day_section(
    session: Session, subject: SessionSubject, as_of: dt.date, plan_prov: BriefProvenance | None
) -> ContextDay:
    day = subject.day
    summary = subject.summary
    other_planned: list[ContextOtherSession] = []
    matched_by_activity: dict[str, str] = {}
    if summary is not None and summary.planned is not None:
        for e in summary.planned.sessions:
            if e.matched_activity_id:
                matched_by_activity[e.matched_activity_id] = e.id
            if e.date != day or (subject.entry is not None and e.id == subject.entry.id):
                continue
            other_planned.append(ContextOtherSession(
                session_id=e.id, sport=e.sport, title=e.title, purpose=e.purpose,
                estimated_minutes=e.duration_minutes, executed=e.executed, matched_activity_key=e.matched_activity_id,
            ))
    keys = _keys_by_result_id(session, [o.matched_activity_key for o in other_planned if o.matched_activity_key])
    for other in other_planned:
        if other.matched_activity_key is not None:
            other.matched_activity_key = keys.get(other.matched_activity_key, other.matched_activity_key)

    from_dt, to_dt = utc_bounds_for_local_days(day, day)
    others = [a for a in activities_between(session, from_dt, to_dt) if a.id != subject.activity.id]
    other_keys = _keys_by_result_id(session, [str(a.id) for a in others])
    clocks = raw_clocks(session, [a.raw_activity_id for a in others])
    other_activities = [
        ContextOtherActivity(
            activity_key=other_keys.get(str(a.id), str(a.id)), sport=a.sport_type.value,
            started_at=athlete_local(a.started_at).isoformat() if has_clock_time(a, clocks) else None,
            minutes=int(a.duration_minutes), load=a.load_score,
            matched_session_id=matched_by_activity.get(str(a.id)),
        )
        for a in sorted(others, key=lambda a: (a.started_at, str(a.id)))
    ]
    provenance = [_prov("activities", f"activity_results on {day.isoformat()}", as_of)]
    if plan_prov is not None:
        provenance.insert(0, plan_prov)
    return ContextDay(
        date=day.isoformat(),
        weekday=weekday_name(day),
        other_planned=other_planned,
        other_activities=other_activities,
        provenance=provenance,
    )


def _prior_load_section(session: Session, subject: SessionSubject, as_of: dt.date) -> ContextPriorLoad:
    started = naive_utc(subject.activity.started_at)
    from_dt = started - dt.timedelta(hours=PRIOR_LOAD_HOURS)
    rows = [
        a for a in activities_between(session, from_dt, started)
        if a.id != subject.activity.id and naive_utc(a.started_at) < started
    ]
    by_sport: dict[str, list[ActivityResult]] = {}
    for a in rows:
        by_sport.setdefault(a.sport_type.value, []).append(a)
    loads: list[SportLoad] = []
    for sport in sorted(by_sport):
        group = by_sport[sport]
        scored = [a.load_score for a in group if a.load_score is not None]
        loads.append(SportLoad(
            sport=sport, sessions=len(group), minutes=sum(int(a.duration_minutes) for a in group),
            load=round(sum(scored), 1) if scored else None, sessions_without_load=len(group) - len(scored),
        ))
    total = [s.load for s in loads if s.load is not None]
    return ContextPriorLoad(
        hours=PRIOR_LOAD_HOURS,
        from_utc=from_dt.isoformat(),
        to_utc=started.isoformat(),
        by_sport=loads,
        total_load=round(sum(total), 1) if total else None,
        provenance=[_prov("activities", f"activity_results in the {PRIOR_LOAD_HOURS} h before the start", as_of,
                          "device and self-reported alike; a superseded self-report has no row")],
    )


def _wellness_day(view: WellnessResult | None, day: dt.date, metrics: Iterable[WellnessMetric]) -> ContextWellnessDay:
    """One block: ``metrics`` on ``day``, each against its chronic median.

    Three ways to be ``not_observed``, each said for what it is: the sync wrote no row
    for the day; it wrote rows, none for these metrics; or its rows here observed
    nothing, and ``statuses`` counts what it recorded instead (bug hunt BH-91).
    """
    names = sorted(m.value for m in metrics)
    entry = next((d for d in view.days if d.date == day), None) if view is not None else None
    if entry is None or not entry.stored_metrics:
        return ContextWellnessDay(date=day.isoformat(), status="not_observed", note="no wellness row for the day")
    if not set(names) & set(entry.stored_metrics):
        return ContextWellnessDay(
            date=day.isoformat(), status="not_observed", note="no wellness row for these metrics on the day",
        )
    statuses: dict[str, int] = {}
    for name in names:
        status = entry.observation_status[name]
        statuses[status] = statuses.get(status, 0) + 1
    baselines = [entry.baselines[name] for name in names]
    values = [
        WellnessMetricValue(
            metric=name, observed_value=b.observed_value, chronic_median=b.chronic_median,
            z_chronic=b.z_chronic, deviation_chronic=b.deviation_chronic,
        )
        for name, b in zip(names, baselines, strict=True)
        if b.observed_value is not None
    ]
    if not values:
        return ContextWellnessDay(
            date=day.isoformat(), status="not_observed", statuses=statuses,
            note="rows exist but no metric was observed (see statuses)",
        )
    return ContextWellnessDay(date=day.isoformat(), status="observed", metrics=values, statuses=statuses)


def _evening(session: Session, morning: dt.date, ill: frozenset[dt.date]) -> ContextEvening | None:
    """The evening before ``morning``'s last finish and the night's habitual onset
    (``evening_finish.evening_before``, on ``ill``, the wellness view's ill days)."""
    evening = evening_before(session, morning, ill=ill)
    finish = evening.finish
    if finish is None:
        return None
    return ContextEvening(activity_key=finish.activity_key, sport=finish.sport, workout_type=finish.workout_type,
                          minutes=finish.minutes, ended_at=athlete_local(finish.ended).isoformat(),
                          habitual_onset=evening.onset_clock())


def _illnesses(session: Session, subject: SessionSubject, illness: IllnessWindow, as_of: dt.date,
               ) -> list[ContextIllness]:
    """The recorded illnesses of the :data:`ILLNESS_WINDOW_DAYS` days to the session's day, each closed before
    that day with the days from its last day and the activities on the days between, the session's own day not
    among them (the module docstring)."""
    day = subject.day
    out: list[ContextIllness] = []
    for span in illness.spans:
        if not span.overlaps(day - dt.timedelta(days=ILLNESS_WINDOW_DAYS - 1), day, as_of):
            continue
        view = span.agent_view()
        before = span.last_day is not None and span.last_day < day
        since = (len(activities_on_days(session, span.last_day + dt.timedelta(days=1), day - dt.timedelta(days=1)))
                 if before else None)
        out.append(ContextIllness(id=view["id"], first_day=view["first_day"], last_day=view["last_day"],
                                  days_before=(day - span.last_day).days if before else None, activities_since=since))
    return out


def _wellness_section(session: Session, subject: SessionSubject, as_of: dt.date) -> ContextWellness:
    from traen.plan.items_read import ILLNESS_NOT_READ, illness_window

    day = subject.day
    after = day + dt.timedelta(days=1)
    metrics = [m.value for m in OVERNIGHT_METRICS]
    # The recorded illnesses over the mornings and the reach their references read, handed in
    # (D221): the 28-day references leave their days out, as every baseline read does. None on
    # the read-only role, which cannot read the plan store.
    illness = illness_window(session, day - dt.timedelta(days=context_days(metrics, ill=True)), after, today=as_of)
    # `today=as_of`: the day still running is the one the read is pinned to, never the clock's.
    view = get_wellness_view(
        session, days=2, end_date=after, today=as_of, metrics=metrics,
        ill_days=dict(illness.days) if illness is not None else None,
    )
    note = (
        "the mornings are the overnight HRV, resting HR and sleep duration; the morning after is present only "
        "when that day's observation exists"
    )
    if illness is None:
        note += f"; illnesses {ILLNESS_NOT_READ}"
    elif view is not None and ILL_NOTE in view.notes:
        note += f"; {ILL_NOTE}"
    ill = frozenset(illness.days) if illness is not None else frozenset()
    mornings = [_wellness_day(view, morning, OVERNIGHT_METRICS).model_copy(
        update={"evening_before": _evening(session, morning, ill)}) for morning in (day, after)]
    return ContextWellness(
        morning_of=mornings[0],
        morning_after=mornings[1],
        illnesses=_illnesses(session, subject, illness, as_of) if illness is not None else [],
        illnesses_note=ILLNESS_NOT_READ if illness is None else None,
        provenance=[_prov("wellness", f"wellness_observations {day.isoformat()}..{after.isoformat()}", as_of, note),
                    _prov("activities", f"activity_results {day - dt.timedelta(days=1)} noon..{after} noon", as_of,
                          "each morning's evening before, from its noon to the night's sleep start: its last "
                          "finish; the night's habitual onset from the sleep windows of the 28 nights before")],
    )


def _words_section(session: Session, subject: SessionSubject, as_of: dt.date) -> ContextAthleteWords:
    raw = subject.raw
    report = reports_by_raw_id(session, [raw.id]).get(raw.id)
    report_view = build_view(session, raw, report).agent_view() if report is not None else None
    # The plan's dose beside the intake, first, as week_review(detail) sets `fuelling.prescribed` beside
    # `recorded` (`execution._session_report`): the record's duration band is a consensus reference, never
    # the plan, and it stays as it does there.
    dose = getattr(subject.planned.prescription, "fuelling", None) if subject.planned is not None else None
    if report_view is not None and dose is not None and "fuelling" in report_view:
        report_view["fuelling"] = {"prescribed": dose.model_dump(mode="json", exclude_none=True),
                                   **report_view["fuelling"]}
    comments: list[ContextComment] = []
    planned_id = subject.planned.id if subject.planned is not None else None
    if planned_id:
        rows = session.execute(
            select(SessionComment).where(SessionComment.session_id == planned_id)
            .order_by(SessionComment.created_at, SessionComment.id)
        ).scalars().all()
        comments = [ContextComment(id=r.id, created_at=r.created_at, body=r.body) for r in rows]
    provenance = [
        _prov("session_report", f"session_reports:{subject.activity_key}", as_of,
              "the post-session record" if report is not None else "no post-session record"),
        _prov(
            "interactions",
            f"session_comments:{planned_id}" if planned_id else "session_comments (no planned session to attach to)",
            as_of,
        ),
    ]
    return ContextAthleteWords(
        session_report=report_view,
        **effort_beyond_record(subject.activity, report),
        athlete_notes=subject.activity.athlete_notes,
        comments=comments,
        provenance=provenance,
    )


def _comparables_section(session: Session, subject: SessionSubject, as_of: dt.date) -> ContextComparables:
    """The newest comparable sessions by structure signature — ``session_history``'s
    read, bounded to :data:`CONTEXT_COMPARABLES` (#321)."""
    history = build_history(session, subject=subject, months=HISTORY_MONTHS, limit=CONTEXT_COMPARABLES)
    window = history.window
    if history.matched == 0:
        note = (
            f"no comparable session in the {window.months} months before this one "
            f"({window.from_date}..{window.to_date}; {history.candidates} {subject.activity.sport_type.value} "
            f"session(s) signed) for signature {history.signature.string}"
        )
    else:
        note = (
            f"the newest {len(history.matches)} of {history.matched} comparable session(s) in the "
            f"{window.months} months before this one ({window.from_date}..{window.to_date}) for signature "
            f"{history.signature.string}"
        )
    return ContextComparables(
        status="carried",
        note=note,
        signature=history.signature.string,
        window=window,
        candidates=history.candidates,
        matched=history.matched,
        sessions=history.matches,
        truncated=history.truncated,
        flagged_left_out=(
            flagged_count_sentence(
                len(history.flagged_left_out), "left out of the comparable sessions", keys=history.flagged_left_out,
            ) if history.flagged_left_out else None
        ),
        # The ref names the signature, not a call: session_history is not a published tool.
        provenance=[_prov(
            "session_history", f"signature {history.signature.string}", as_of,
            f"{window.from_date}..{window.to_date}; each match's anchors are as of its own day",
        )],
    )


def build_context(session: Session, subject: SessionSubject, *, as_of: dt.date) -> SessionContext:
    """The context for one subject as of ``as_of`` (see the module docstring)."""
    reads: list[BriefProvenance] = [_prov("clock", "as_of", as_of, "the athlete day the tool pinned when it read")]
    activity = _activity_section(subject, as_of)
    reads += activity.provenance
    planned, planned_note, plan_prov = _planned_section(subject, as_of)
    if plan_prov is not None:
        reads.append(plan_prov)
    day = _day_section(session, subject, as_of, plan_prov)
    reads += [p for p in day.provenance if p is not plan_prov]
    prior = _prior_load_section(session, subject, as_of)
    reads += prior.provenance
    wellness = _wellness_section(session, subject, as_of)
    reads += wellness.provenance
    words = _words_section(session, subject, as_of)
    reads += words.provenance
    comparables = _comparables_section(session, subject, as_of)
    reads += comparables.provenance
    return SessionContext(
        activity_key=subject.activity_key,
        as_of=as_of.isoformat(),
        activity=activity,
        planned=planned,
        planned_note=planned_note,
        day=day,
        prior_load=prior,
        wellness=wellness,
        athlete_words=words,
        comparables=comparables,
        coverage=subject.coverage,
        reads=reads,
        not_carried=list(NOT_CARRIED),
    )
