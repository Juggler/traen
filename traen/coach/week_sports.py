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
- **not read** (:data:`UNREAD`, said once in :data:`LEGEND`): the planned side, or the time in zone, when its read
  does not answer, the rest of the row and of ``week_review`` standing. The planned side is not read on a role
  that cannot read the plan store (``items_read.items_readable``, asked first: the audit's commitments read the
  standing facts that close a sport, and the refused query would abort the review's transaction), and when the
  audit raises, as it does on a stored session of the span it reads that no longer loads. Each read runs in a
  savepoint, so a database error leaves the review's transaction usable; the exception is logged by its type
  alone (its text can quote a stored title).

Side by side, no difference or ratio between the columns (E-S20, E-S35).
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable
from typing import TypeVar

import structlog
from sqlalchemy.orm import Session

from traen.analytics.audit.models import SportRamp
from traen.analytics.week import WeekSummary
from traen.coach.dose import INTENSITY_DONE_RULE, _n, load_text, planned_min_text, sport_intensity
from traen.output import tsv_table

log = structlog.get_logger(__name__)

_T = TypeVar("_T")

#: The row's columns, in order.
COLUMNS = ["sport", "planned_min", "planned_load", "done_min", "done_load", "sessions_done", "done_km",
           "time_in_zone"]
#: A cell whose read did not answer (the module docstring).
UNREAD = "not read"
#: What the row's columns are, said once beside it.
LEGEND = ("planned: stored sessions and commitments, load estimated on today's thresholds (a past week's too) with "
          f"its bases; done: every activity of the week; rehab: strength typed rehab or mobility; time_in_zone "
          f"through today {INTENSITY_DONE_RULE}; {UNREAD}: could not be read, not 0")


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


def _session_rows(iso_week: str) -> dict[str, str]:
    """``{session id: its row}`` for the week's stored sessions (``audit.common.row_sport``); none when the week
    fails to load, its activities then counted on their own sports."""
    from traen.analytics.audit.common import row_sport
    from traen.plan.file_io import PlanLoadError
    from traen.plan.loader import load_week_file

    try:
        week = load_week_file(iso_week)
    except PlanLoadError:
        return {}
    return {s.id: row_sport(s) for s in (week.sessions if week is not None else ()) if s.id}


def week_sports(session: Session, summary: WeekSummary, *, today: dt.date) -> str:
    """The TSV of :data:`COLUMNS` for ``summary``'s week, sports in the audit's order, then the done ones it
    does not plan (the module docstring)."""
    from traen.analytics.intensity_done import intensity_done

    planned = _planned(session, summary.week, today=today)
    rows = _session_rows(summary.week)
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
        table.append({
            "sport": sport, "planned_min": planned_min, "planned_load": planned_load,
            "done_min": did["minutes"] if did else 0,
            "done_load": _n(did["load"]) if did else "0",
            "sessions_done": did["sessions"] if did else 0,
            "done_km": round(did["km"], 1) if did and did["km"] is not None else "-",
            "time_in_zone": in_zone,
        })
    return tsv_table(table, columns=COLUMNS) if table else "nothing planned or done this week"
