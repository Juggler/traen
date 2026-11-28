"""A week's role on Today and the Calendar: the plan's ``week`` item of that ISO week, with the phase
whose span holds it.

Read through ``traen.plan.items_read`` only, as the athlete the session is scoped to. The view says
what the plan holds for the week and no verdict on it: nothing here compares the week's sessions or
hours with its role.
"""

from __future__ import annotations

import datetime as dt

from sqlalchemy.orm import Session

from traen.plan.dates import monday_of, week_monday
from traen.plan.items_read import set_phases, set_weeks
from traen.schemas.dashboard import WeekRoleView
from traen.schemas.plan_items import PhaseFormat, WeekFormat

#: What a screen shows of an item's text, at most: the formats' own caps (``Text600``, ``Title``).
#: The write refuses longer text; a row written otherwise is clipped here, never refused, since the
#: screens that read it open the app.
INTENT_CHARS = 600
TITLE_CHARS = 120


def _clip(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _place(phase: PhaseFormat, monday: dt.date) -> tuple[int, int]:
    """The week's number in the phase (1-based) and the phase's length, both in whole weeks from the
    Monday of the phase's first week."""
    first = monday_of(phase.starts_on)
    return (monday - first).days // 7 + 1, (phase.ends_on - first).days // 7 + 1


def _view(week: WeekFormat, phases: list[PhaseFormat]) -> WeekRoleView:
    """The week's role, its intent clipped to ``INTENT_CHARS``, its hours, and the phase it sits in.

    The phase is the first of ``phases`` (earliest start first) whose span shares a day with the week.
    The item write refuses two ``set`` phases sharing a day (``PHASE_OVERLAP``) and a phase that is not
    whole weeks, Monday to Sunday (``PHASE_WEEKS``), so there is at most one; a row written around the
    gate that overlaps another is read as the earlier, and one that ends before it starts is read as no
    phase at all, so the week never reads "week 1 of 0"."""
    monday = week_monday(week.week)
    sunday = monday + dt.timedelta(days=6)
    phase = next((p for p in phases if p.starts_on <= p.ends_on and p.starts_on <= sunday and monday <= p.ends_on),
                 None)
    number, count = _place(phase, monday) if phase is not None else (None, None)
    return WeekRoleView(
        role=week.role, intent=_clip(week.intent, INTENT_CHARS),
        hours_min=week.hours.min if week.hours is not None else None,
        hours_max=week.hours.max if week.hours is not None else None,
        phase_title=_clip(phase.title, TITLE_CHARS) if phase is not None else None,
        phase_week=number, phase_weeks=count,
    )


def week_roles(session: Session, iso_weeks: list[str], *,
               week_items: dict[str, WeekFormat] | None = None) -> dict[str, WeekRoleView]:
    """The role of each of ``iso_weeks`` that a ``set`` week item names, by ISO week, from
    ``week_items`` when the caller has read them already (else one read); the phases are read only
    when one does."""
    source = week_items if week_items is not None else set_weeks(session, iso_weeks)
    weeks = {iso: source[iso] for iso in iso_weeks if iso in source}
    if not weeks:
        return {}
    phases = set_phases(session)
    return {iso: _view(week, phases) for iso, week in weeks.items()}
