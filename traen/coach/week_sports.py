"""``week_review``'s per-sport row: the week's planned and done minutes and load and its time in zone (WORKLOG D232).

One row per sport, each number from the reader that defines it, rendered by that reader's printer, so the week
reads the same here as in the session write's dose and the brief:

- **planned**: the dated audit's ramp for the week (``coach.audit_read.build_dated_audit``), the figures the dose's
  ``sports`` table prints: minutes and load of the stored sessions and the declared commitments' occurrences,
  the commitment minutes named, the load with the bases it stands on (``dose.load_text``, E-S100). A sport the
  ramp lists for its history alone, nothing planned and nothing done, has no row. A week a stored session of which
  fails to load reads :data:`UNREADABLE` planned, the rest of the read standing.
- **done**: the week summary's activities (``analytics.week``), every one of the week, matched or not: minutes,
  load as stored, sessions and distance, the totals ``week_review`` printed per sport before this row.
- **rehab apart** (``audit.common.row_sport``, WORKLOG D223): a strength session typed rehab or mobility is its own
  row on both sides; an activity counts on the row of the session it completed.
- **time in zone** through today: ``traen.analytics.intensity_done``'s one rule (one basis per activity, the
  summary-only heart rate apart, the anchors named, E-S206), printed as the dose prints it
  (``dose.sport_intensity``); run, ride and swim only.

Side by side, no difference or ratio between the columns (E-S20, E-S35).
"""

from __future__ import annotations

import datetime as dt

from sqlalchemy.orm import Session

from traen.analytics.audit.models import SportRamp
from traen.analytics.week import WeekSummary
from traen.output import tsv_table

#: The row's columns, in order.
COLUMNS = ["sport", "planned_min", "planned_load", "done_min", "done_load", "sessions", "distance_km",
           "time_in_zone"]
#: The planned cells of a week a stored session of which does not load.
UNREADABLE = "not readable"
#: What the row's columns are, said once beside it.
LEGEND = ("planned: stored sessions and commitments, load estimated as put_sessions' dose estimates it, "
          "with its bases; done: every activity of the week; rehab: strength typed rehab or mobility; "
          "time_in_zone through today, one basis per activity (HR lags short reps)")


def _planned(session: Session, iso_week: str, *, today: dt.date) -> dict[str, SportRamp] | None:
    """The week's ramp rows by sport, or None when a stored session of the span fails to load (a row the
    schema no longer reads; ``coach.write.repredict`` counts the same rows as invalid)."""
    from pydantic import ValidationError

    from traen.coach.audit_read import build_dated_audit
    from traen.plan.dates import week_monday
    from traen.plan.file_io import PlanLoadError

    monday = week_monday(iso_week)
    try:
        report = build_dated_audit(session, start=monday, end=monday, evidence_date=today)
    except (PlanLoadError, ValidationError):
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


def _n(value: float) -> str:
    return f"{value:.0f}"


def week_sports(session: Session, summary: WeekSummary, *, today: dt.date) -> str:
    """The TSV of :data:`COLUMNS` for ``summary``'s week, sports in the audit's order, then the done ones it
    does not plan (the module docstring)."""
    from traen.analytics.intensity_done import intensity_done
    from traen.coach.dose import load_text, sport_intensity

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
    zoned = ({r.sport: r for r in intensity_done(session, start=summary.start_date, end=min(summary.end_date, today))}
             if summary.start_date <= today else {})
    # The ramp also lists a sport with only history behind it; nothing planned and nothing done is no row.
    shown = [sport for sport, row in (planned or {}).items() if row.session_count or sport in done]
    sports = [*shown, *(sport for sport in done if sport not in shown)]
    table = []
    for sport in sports:
        plan, did = (planned or {}).get(sport), done.get(sport)
        if planned is None:
            planned_min = planned_load = UNREADABLE
        elif plan is None:
            planned_min = planned_load = "0"
        else:
            planned_min = _n(plan.planned_minutes) + (
                f" ({_n(plan.commitment_minutes)} commitment)" if plan.commitment_minutes else "")
            planned_load = load_text(plan)
        table.append({
            "sport": sport, "planned_min": planned_min, "planned_load": planned_load,
            "done_min": did["minutes"] if did else 0,
            "done_load": "0" if not did else "-" if did["load"] is None else _n(did["load"]),
            "sessions": did["sessions"] if did else 0,
            "distance_km": round(did["km"], 1) if did and did["km"] is not None else "-",
            "time_in_zone": sport_intensity(zoned[sport]).removeprefix(f"{sport} ") if sport in zoned else "-",
        })
    return tsv_table(table, columns=COLUMNS) if table else "nothing planned or done this week"
