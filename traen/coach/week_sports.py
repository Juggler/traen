"""``week_review``'s per-sport row: the week's planned and done minutes and load and its time in zone (WORKLOG D232).

One row per sport, each number from the reader that defines it, rendered by that reader's printer, so the week
reads the same here as in the session write's dose and the brief:

- **planned**: the dated audit's ramp for the week (``coach.audit_read.build_dated_audit``), the figures the dose's
  ``sports`` table prints: minutes and load of the stored sessions and the declared commitments' occurrences,
  the commitment minutes named (``dose.planned_min_text``), the load with the bases it stands on
  (``dose.load_text``, E-S100), each session's load estimated on today's thresholds, a past week's too, as the
  audit costs every day but today (``zones_view.day_inputs``). A sport the ramp lists for its history alone,
  nothing planned and nothing done, has no row.
- **done**: the week summary's activities (``analytics.week``), every one of the week, matched or not: minutes,
  load as stored, sessions and distance, the totals ``week_review`` printed per sport before this row.
- **rehab apart** (``audit.common.row_sport``, WORKLOG D223): a strength session typed rehab or mobility is its own
  row on both sides; an activity counts on the row of the session it completed.
- **time in zone** through today: ``traen.analytics.intensity_done``'s one rule (one basis per activity, the
  summary-only heart rate apart, the anchors named, E-S206), printed as the dose prints it
  (``dose.sport_intensity``); run, ride and swim only.
- **planned easy time in zone** (WORKLOG D245): the same time in zone over the runs, rides and swims that completed
  a planned easy session: one whose effective intensity is easy (``plan.validation.effective_intensity``) AND whose
  workout type intends easy work (``plan_vocabulary.EASY_INTENT_TYPES``), so a tempo run or a race-pace swim the
  label calls easy is not in it. Beside it, how many of those sessions prescribe reps (strides; the comparator's
  ``adherence.prescribes_repetitions`` over ``comparator_plan``), carry a stored HR finding, or were recorded on a
  wrist sensor: easy-day control read per intent and across sessions (Seiler 2007, E-S240), each session's own
  facts under its day. Facts only, no verdict, cutoff or flag (E-S187).
- **each session's facts** (:func:`session_facts`, D245): beside each run, ride and swim under its day, its own
  time in zone on its one basis, the athlete's RPE and feel (``efficiency.resolve_effort``), ``hr_sensor``
  (``wrist`` for a wrist optical recording; ``strap, 28 of 61 min`` for a run whose strap measured too little of it for
  an average) and its stored HR findings (``analytics.hr_findings.findings_by_raw``, one query
  for the week, ``start plateau 0-9 min``); and beside each planned session its effective intensity.
- **not read** (:data:`UNREAD`, said once in :data:`LEGEND`): the planned side, the time in zone, or the
  planned-easy cell's HR findings, when its read does not answer, the rest of the row and of ``week_review``
  standing. The planned side is not read on a role that cannot read the plan store
  (``items_read.items_readable``, asked first: the audit's commitments read the standing facts that close a
  sport, and the refused query would abort the review's transaction), and when the audit raises, as it does on
  a stored session of the span it reads that no longer loads. Each read runs in a
  savepoint, so a database error leaves the review's transaction usable; the exception is logged by its type
  alone (its text can quote a stored title).

Side by side, no difference or ratio between the columns (E-S20, E-S35).
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Callable
from typing import NamedTuple, TypeVar

import structlog
from sqlalchemy.orm import Session

from traen.analytics.audit.constants import ENDURANCE_SPORTS
from traen.analytics.audit.models import SportRamp
from traen.analytics.week import WeekSummary
from traen.coach.dose import INTENSITY_DONE_RULE, _n, load_text, planned_min_text, sport_intensity, zoned_parts
from traen.db.models import ActivityResult
from traen.enums import HrSource
from traen.output import tsv_table
from traen.plan.schema import PlannedSession
from traen.schemas.strap_hr import strap_hr_of

log = structlog.get_logger(__name__)

_T = TypeVar("_T")

#: The row's columns, in order.
COLUMNS = ["sport", "planned_min", "planned_load", "done_min", "done_load", "sessions_done", "done_km",
           "time_in_zone", "planned_easy_time_in_zone"]
#: A cell whose read did not answer (the module docstring).
UNREAD = "not read"
#: What the row's columns are, said once beside it. The time in zone's basis rule is said short here and in full
#: once, in ``traen.analytics.intensity_done``'s docstring (E-S241, E-S242), which this points to.
LEGEND = ("planned: stored sessions and commitments, load estimated on today's thresholds (a past week's too) with "
          f"its bases; done: every activity of the week; rehab: strength typed rehab or mobility; time_in_zone "
          f"through today, {INTENSITY_DONE_RULE}, late in a long ride power reads low; planned_easy_time_in_zone: "
          "the same over sessions done for an easy-intent plan, with how many prescribe reps, carry an hr_finding or "
          f"were on a wrist sensor; {UNREAD}: could not be read, not 0")


def _contained(session: Session, read: Callable[[], _T], *, part: str) -> _T | None:
    """``read()`` in a savepoint, or None when it raises, logged by the exception's type alone."""
    try:
        with session.begin_nested():
            return read()
    except Exception as exc:  # noqa: BLE001 — week_review stands without this part
        log.warning("week_review per-sport read failed", part=part, error_type=type(exc).__name__)
        return None


def _planned(session: Session, iso_week: str, *, today: dt.date) -> dict[str, SportRamp] | None:
    """The ramp's rows of ``iso_week`` by sport, as the dose reads them; None when the planned side is not read:
    on a role that cannot read the plan store, or when the audit raises (the module docstring)."""
    from traen.coach.audit_read import build_dated_audit
    from traen.plan.dates import week_monday
    from traen.plan.items_read import items_readable

    if not items_readable(session):
        return None
    monday = week_monday(iso_week)
    report = _contained(session, lambda: build_dated_audit(session, start=monday, end=monday, evidence_date=today),
                        part="planned")
    if report is None:
        return None
    return {row.sport: row for week in report.weeks if week.iso_week == iso_week for row in week.ramp.sports}


def _week_sessions(session: Session, iso_week: str) -> dict[str, PlannedSession] | None:
    """``{session id: session}`` for the week's stored sessions; None when the week fails to load."""
    from traen.plan.file_io import PlanLoadError
    from traen.plan.loader import load_week_file

    try:
        week = load_week_file(session, iso_week)
    except PlanLoadError:
        return None
    return {s.id: s for s in (week.sessions if week is not None else ()) if s.id}


def _session_rows(sessions: dict[str, PlannedSession] | None) -> dict[str, str]:
    """``{session id: its row}`` for the week's stored sessions (``audit.common.row_sport``); none when the week
    fails to load, its activities then counted on their own sports."""
    from traen.analytics.audit.common import row_sport

    return {sid: row_sport(s) for sid, s in (sessions or {}).items()}


# ── each session's facts (D245) ──────────────────────────────────────────────


def finding_text(findings) -> str:
    """``start plateau 0-9 min, low reading 40-44 min``: each stored finding's shape and its stretch in whole
    minutes of elapsed time, the start rounded down and the end up (``analytics.hr_findings.StoredFinding``)."""
    return ", ".join(f"{f.shape.replace('_', ' ')} {f.start_s // 60}-{-(-f.end_s // 60)} min" for f in findings)


def prescribes_reps(planned: PlannedSession) -> bool:
    """Whether a planned run, ride or swim prescribes reps (strides): the comparator's own reading of its
    structure (``adherence.comparator_plan``, ``prescribes_repetitions``), so an easy lead-in is no rep."""
    from traen.analytics.adherence import comparator_plan, declares_test, prescribes_repetitions
    from traen.enums import SportType
    from traen.transformers.plan_flattener import flatten_plan

    dump = planned.prescription.model_dump()
    info = dump.get("general_info") or {}
    test = declares_test(info)
    bouts = comparator_plan(flatten_plan(SportType(planned.sport), dump.get("session_structure") or []),
                            declared_test=test)
    return prescribes_repetitions([b for b in bouts if b.intent == "work"], declared_test=test)


def is_planned_easy(planned: PlannedSession) -> bool:
    """A run, ride or swim whose effective intensity is easy AND whose workout type intends easy work (the module
    docstring)."""
    from traen.plan.validation import effective_intensity
    from traen.schemas.plan_vocabulary import EASY_INTENT_TYPES

    info = getattr(planned.prescription, "general_info", None)
    workout_type = getattr(info, "workout_type", None)
    return (planned.sport in ENDURANCE_SPORTS and effective_intensity(planned) == "easy"
            and workout_type in EASY_INTENT_TYPES.get(planned.sport, frozenset()))


class WeekFacts(NamedTuple):
    """The week's per-session facts (:func:`session_facts`)."""

    #: ``{activity id: its facts}`` for each run, ride and swim with one: ``time_in_zone``, ``rpe``, ``feel``,
    #: ``hr_sensor``, ``hr_finding``, each only when present.
    activities: dict[str, dict]
    #: ``{session id: its effective intensity}`` (easy, quality, hard) for each planned session.
    intensities: dict[str, str]
    #: ``{sport: the planned_easy_time_in_zone cell}``; None when the week's plan did not load.
    planned_easy: dict[str, str] | None
    #: The week's stored sessions by id (``_week_sessions``), loaded once for the review; None when the week
    #: failed to load.
    sessions: dict[str, PlannedSession] | None


def _strap_part(a: ActivityResult) -> str | None:
    """``strap, 28 of 61 min`` for a run whose strap measured too little of it for an average heart rate."""
    strap = strap_hr_of(a.strap_hr)
    return f"strap, {strap.minutes}" if strap is not None and a.avg_hr is None else None


def _planned_easy_cell(acts: list[ActivityResult], *, reps: int, findings: int | None, wrist: int) -> str:
    """``hr low 98 · mid 7 min, 3 sessions (reps 1, hr_finding 1, wrist 0)``; ``hr_finding not read`` when the
    findings' read did not answer (``findings`` None: :data:`UNREAD`, never 0)."""
    from traen.analytics.intensity_done import tally

    rows = tally(acts, day_of=lambda _: dt.date.min)
    zoned = ", ".join(zoned_parts(rows[0])) if rows else ""
    unzoned = f"{_n(rows[0].unzoned)} min unzoned" if rows and rows[0].unzoned >= 0.5 else ""
    minutes = ", ".join(part for part in (zoned, unzoned) if part) or "0 min"
    n = len(acts)
    return (f"{minutes}, {n} {'session' if n == 1 else 'sessions'} "
            f"(reps {reps}, hr_finding {UNREAD if findings is None else findings}, wrist {wrist})")


def session_facts(session: Session, summary: WeekSummary, *, today: dt.date) -> WeekFacts:
    """Each run, ride and swim's own facts and each planned session's effective intensity for ``summary``'s week,
    and the planned-easy cells (the module docstring): the week's activities from the request's one history read,
    the post-session records and the HR findings one query each, every read in a savepoint, so one that fails
    costs its facts alone."""
    from traen.analytics.activity_history import activities_on_days
    from traen.analytics.efficiency import resolve_effort
    from traen.analytics.hr_findings import findings_by_raw
    from traen.analytics.intensity_done import activity_intensity
    from traen.interactions.session_report import reports_by_raw_id
    from traen.plan.validation import effective_intensity

    sessions = _week_sessions(session, summary.week)
    acts = [a for a in activities_on_days(session, summary.start_date, summary.end_date)
            if a.sport_type.value in ENDURANCE_SPORTS]
    raw_ids: list[uuid.UUID] = [a.raw_activity_id for a in acts]
    # None when the read did not answer: the planned-easy cell then says not read, never 0 findings.
    found = _contained(session, lambda: findings_by_raw(session, raw_ids), part="hr_finding")
    records = _contained(session, lambda: reports_by_raw_id(session, raw_ids), part="effort")
    facts: dict[str, dict] = {}
    for a in acts:
        row = activity_intensity(a)
        parts = zoned_parts(row) if row is not None else []
        effort = resolve_effort(a, records.get(a.raw_activity_id)) if records is not None else None
        entry = {
            "time_in_zone": ", ".join(parts) if parts else None,
            "rpe": effort.rpe if effort is not None else None,
            "feel": effort.feel if effort is not None else None,
            "hr_sensor": "wrist" if a.hr_source is HrSource.WRIST_OPTICAL else _strap_part(a),
            "hr_finding": finding_text(found[a.raw_activity_id]) if found and a.raw_activity_id in found else None,
        }
        if any(v is not None for v in entry.values()):
            facts[str(a.id)] = {k: v for k, v in entry.items() if v is not None}
    if sessions is None:
        return WeekFacts(activities=facts, intensities={}, planned_easy=None, sessions=None)
    by_id = {str(a.id): a for a in acts}

    def planned_easy() -> dict[str, str]:
        easy: dict[str, list[ActivityResult]] = {}
        counts: dict[str, list[int]] = {}
        for day in summary.days:
            for entry in day.activities:
                planned = sessions.get(entry.planned_session_id or "") if entry.matched else None
                a = by_id.get(entry.activity_id)
                if planned is None or a is None or not is_planned_easy(planned):
                    continue
                easy.setdefault(planned.sport, []).append(a)
                n = counts.setdefault(planned.sport, [0, 0, 0])
                n[0] += prescribes_reps(planned)
                n[1] += found is not None and a.raw_activity_id in found
                n[2] += a.hr_source is HrSource.WRIST_OPTICAL
        return {sport: _planned_easy_cell(rows, reps=counts[sport][0],
                                          findings=counts[sport][1] if found is not None else None,
                                          wrist=counts[sport][2]) for sport, rows in easy.items()}

    # Each session's STORED effective intensity (``general_info.effective_intensity``), which refreshes only when a
    # write touches the session: a past session is never rewritten, so it keeps the rules it was written under,
    # where plan_audit derives it live. A live derivation here needs the anchors (``zones_view.day_inputs``, a
    # pipeline read) beside the plan, so the stored word stands (WORKLOG D245).
    return WeekFacts(activities=facts, intensities={sid: effective_intensity(s) for sid, s in sessions.items()},
                     planned_easy=_contained(session, planned_easy, part="planned_easy"), sessions=sessions)


def week_sports(session: Session, summary: WeekSummary, *, today: dt.date, facts: WeekFacts | None = None) -> str:
    """The TSV of :data:`COLUMNS` for ``summary``'s week, sports in the audit's order, then the done ones it
    does not plan (the module docstring). ``facts``: :func:`session_facts`, read here when not given."""
    from traen.analytics.intensity_done import intensity_done

    facts = facts if facts is not None else session_facts(session, summary, today=today)
    planned = _planned(session, summary.week, today=today)
    rows = _session_rows(facts.sessions)
    done: dict[str, dict] = {}
    for day in summary.days:
        for a in day.activities:
            sport = rows.get(a.planned_session_id or "", a.sport) if a.matched else a.sport
            row = done.setdefault(sport, {"minutes": 0, "load": None, "sessions": 0, "km": None})
            row["minutes"] += a.minutes
            row["sessions"] += 1
            if a.load_score is not None:
                row["load"] = (row["load"] or 0.0) + a.load_score
            if a.distance_km is not None:
                row["km"] = (row["km"] or 0.0) + a.distance_km
    zoned = None
    if summary.start_date <= today:
        end = min(summary.end_date, today)
        zoned = _contained(session, lambda: {r.sport: r for r in intensity_done(session, start=summary.start_date,
                                                                                 end=end)}, part="time_in_zone")
    # The ramp also lists a sport with only history behind it; nothing planned and nothing done is no row.
    shown = [sport for sport, row in (planned or {}).items() if row.session_count or sport in done]
    sports = [*shown, *(sport for sport in done if sport not in shown)]
    table = []
    for sport in sports:
        plan, did = (planned or {}).get(sport), done.get(sport)
        if planned is None:
            planned_min = planned_load = UNREAD
        elif plan is None:
            planned_min = planned_load = "0"
        else:
            planned_min, planned_load = planned_min_text(plan), load_text(plan)
        if summary.start_date > today:
            in_zone = "-"
        elif zoned is None:
            in_zone = UNREAD
        else:
            in_zone = sport_intensity(zoned[sport]).removeprefix(f"{sport} ") if sport in zoned else "-"
        if summary.start_date > today or sport not in ENDURANCE_SPORTS:
            easy = "-"
        elif facts.planned_easy is None:
            easy = UNREAD
        else:
            easy = facts.planned_easy.get(sport, "-")
        table.append({
            "sport": sport, "planned_min": planned_min, "planned_load": planned_load,
            "done_min": did["minutes"] if did else 0,
            "done_load": _n(did["load"]) if did else "0",
            "sessions_done": did["sessions"] if did else 0,
            "done_km": round(did["km"], 1) if did and did["km"] is not None else "-",
            "time_in_zone": in_zone,
            "planned_easy_time_in_zone": easy,
        })
    return tsv_table(table, columns=COLUMNS) if table else "nothing planned or done this week"
