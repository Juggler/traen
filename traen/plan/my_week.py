"""What the athlete can do when: the rules of their own week, over their standing ``schedule`` entries. Pure.

One home for what everything that reads a day has to know: the training dose and the audit, the Calendar, the
commitments and the events that ask about an empty day.

**How much a day holds** (:func:`time_on`). The most the athlete says it does, everything planned that day included. It
is a limit and never a target: how much of it a day should use follows their training, so no reader sums it over a week
or says how much of it is left (E-S343). A stretch of days that says its own time stands over the usual week; where two
of them cover a day the shorter one says (a camp weekend inside a holiday), a tie the lesser, so the order they were
written in never matters. One that only closes a sport leaves the usual time, since a closed pool takes no hour away.
One that says neither leaves the day's time unknown: the usual week's would be another day's number. A day nobody
stated has no time here, which is not 0 either.

**What a planned day runs into** (:func:`days_outside`): more than its time, or a session of a sport that is closed,
rehab apart, which a closed gym does not stop (E-S207).
Said where the day is read, as a fact: nothing is refused, flagged or moved for it (the owner, 2026-12-30), and the
coach reads it on the day it wrote. A day before today is history, and one with nothing planned runs into nothing.
Against the time counts:

- every planned session, strength and rehab included: rehab takes time, though its day stays a rest day (E-S207);
- a standing commitment only where the athlete declared it inside their training time
  (``CommitmentOccurrence.consumes_availability``);
- a session of theirs tied to that weekday which the plan does not hold yet, no session of its sport being planned that
  day: an athlete who adds a club night to a planned week would read nothing otherwise. It is named, and it counts here
  alone, in no load, week or forecast. It belongs to the usual week, so not on a day whose time a stretch says or leaves
  unknown, and not in a closed sport.

**Which sports are closed** (:func:`closed_on`), and the days a stretch leaves with no time at all
(:func:`without_time`), which explain an empty day like a closed sport does; a weekday whose usual time is 0 does not,
since it names no date.

A stretch whose days are not set yet (``when``, in the athlete's words) covers no day: none is put in its place. What a
day's time counts, which of two stretches says it and how far over is over are traen's conventions (E-S342).
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from types import MappingProxyType
from typing import Any, Final, NamedTuple

from traen.plan.commitments import CommitmentOccurrence
from traen.plan.dates import WEEKDAY_ABBRS, WEEKDAY_CODES, WEEKDAY_INDEX, weekday_code
from traen.schemas.own_week import DayOutside, FixedNotPlanned
from traen.schemas.plan_items import USUAL_TIME, FactWindow, ScheduleFormat

#: How far over its time a day is before it is said. A planned session's length is itself an estimate, built from steps
#: that are rounded, so a day two minutes over is not one the athlete would call too full. No source (E-S342).
OVER_FROM_MIN: Final = 5


def covers(entry: ScheduleFormat, day: dt.date) -> bool:
    """Whether ``entry`` is a stretch of days that holds ``day``, both its ends counted; with no last day it runs on."""
    return entry.starts_on is not None and entry.starts_on <= day <= (entry.ends_on or dt.date.max)


def is_over(entry: ScheduleFormat, today: dt.date) -> bool:
    """Whether ``entry`` is a stretch of days whose last one lies before ``today``."""
    return entry.ends_on is not None and entry.ends_on < today


def name_of(entry: ScheduleFormat) -> str:
    """An entry's title on one line, as each reader's line needs it; empty for the time per day, which has none."""
    return " ".join((entry.title or "").split())


def _days(entry: ScheduleFormat) -> int:
    return ((entry.ends_on or dt.date.max) - entry.starts_on).days


class OwnWeek(NamedTuple):
    """The athlete's own week as a reader of planned days is handed it (``items_read.own_week``): their standing
    ``schedule`` entries, and the sports closed on each day."""

    entries: Sequence[ScheduleFormat] = ()
    closed: Mapping[dt.date, Collection[str]] = MappingProxyType({})


#: The week of an athlete who has said nothing of it.
NOTHING_SAID: Final = OwnWeek()


class DayTime(NamedTuple):
    """The most one day holds, in whole minutes: by the stretch of days called ``stretch``, or, where that is None, by
    the athlete's usual week."""

    minutes: int
    stretch: str | None


def time_on(entries: Iterable[ScheduleFormat], day: dt.date) -> DayTime | None:
    """The most ``day`` holds by the athlete's standing ``entries``; None where they have not said."""
    entries = list(entries)
    by_weekday = next((e.day_minutes for e in entries if e.schedule_type == "time"), None) or {}
    minutes = by_weekday.get(weekday_code(day))
    usual = None if minutes is None else DayTime(minutes, None)
    stretches = [e for e in entries if e.schedule_type == "dates" and covers(e, day)]
    said = [(_days(e), time) for e in stretches if e.minutes is not None
            and (time := usual if e.minutes == USUAL_TIME else DayTime(e.minutes, name_of(e))) is not None]
    if said:
        return min(said, key=lambda each: (each[0], each[1].minutes, each[1].stretch or ""))[1]
    return usual if all(e.sports_closed or e.minutes == USUAL_TIME for e in stretches) else None


class Planned(NamedTuple):
    """One planned session as its day counts it; ``minutes`` is 0 where its length could not be worked out, so the
    day's count is then the least it can be."""

    day: dt.date
    sport: str
    minutes: float
    rehab: bool = False


def days_outside(
    week: OwnWeek, sessions: Iterable[Planned], commitments: Iterable[CommitmentOccurrence], *, today: dt.date,
) -> list[DayOutside]:
    """The days from ``today`` on whose plan falls outside the athlete's own ``week``, in order (the module docstring
    says what counts)."""
    planned: dict[dt.date, list[Planned]] = {}
    for session in sessions:
        if session.day >= today:
            planned.setdefault(session.day, []).append(session)
    committed: dict[dt.date, float] = {}
    for occurrence in commitments:
        if occurrence.consumes_availability:
            committed[occurrence.day] = committed.get(occurrence.day, 0.0) + occurrence.duration_minutes
    out: list[DayOutside] = []
    for day, held in sorted(planned.items()):
        sports, shut = {session.sport for session in held}, set(week.closed.get(day, ()))
        minutes = sum(session.minutes for session in held) + committed.get(day, 0.0)
        facts = _over(week.entries, day, minutes, leaving_out=sports | shut)
        if closed := shut & {session.sport for session in held if not session.rehab}:
            facts["closed"] = sorted(closed)
        if facts:
            out.append(DayOutside(date=day, **facts))
    return out


def _over(entries: Sequence[ScheduleFormat], day: dt.date, minutes: float, *, leaving_out: set[str]) -> dict[str, Any]:
    """What :class:`DayOutside` says of a day that holds ``minutes``, where that is over its time; empty where not.
    The day's fixed sessions count too, but for those of a sport in ``leaving_out``."""
    time = time_on(entries, day)
    if time is None:
        return {}
    fixed = [] if time.stretch is not None else [
        FixedNotPlanned(title=name_of(e), minutes=e.minutes) for e in entries
        if e.schedule_type == "fixed" and e.weekday == weekday_code(day) and e.sport not in leaving_out]
    counted = round(minutes + sum(each.minutes for each in fixed))
    if counted - time.minutes < OVER_FROM_MIN:
        return {}
    return {"counted_min": counted, "time_min": time.minutes, "stretch": time.stretch, "not_planned": fixed or None}


def closed_on(
    entries: Iterable[ScheduleFormat | FactWindow], start: dt.date, end: dt.date,
) -> dict[dt.date, set[str]]:
    """The sports the athlete's stretches of days close, per day of ``start`` … ``end`` (both ends counted). A day on
    which none is closed is absent."""
    out: dict[dt.date, set[str]] = {}
    for entry in entries:
        if entry.sports_closed:
            for day in _covered(entry, start, end):
                out.setdefault(day, set()).update(entry.sports_closed)
    return out


def without_time(entries: Sequence[ScheduleFormat], start: dt.date, end: dt.date) -> set[dt.date]:
    """The days of ``start`` … ``end`` (both ends counted) that a stretch of days leaves with no time at all."""
    nothing = [e for e in entries if e.schedule_type == "dates" and e.minutes == 0]
    return {day for e in nothing for day in _covered(e, start, end)
            if time_on(entries, day) == DayTime(0, name_of(e))}


def _covered(entry: ScheduleFormat | FactWindow, start: dt.date, end: dt.date) -> Iterable[dt.date]:
    """The days of ``start`` … ``end`` a stretch of days holds; none while no day of it is set."""
    if entry.starts_on is None:
        return
    day, last = max(entry.starts_on, start), min(entry.ends_on or end, end)
    while day <= last:
        yield day
        day += dt.timedelta(days=1)


def in_order(entry: ScheduleFormat) -> tuple:
    """Where an entry stands among the others: the time per day, the fixed sessions from Monday on, then the stretches
    by their first day, the ones with no day set yet last."""
    if entry.schedule_type == "time":
        return (0,)
    if entry.schedule_type == "fixed":
        return 1, WEEKDAY_INDEX[entry.weekday], entry.title or "", entry.id or ""
    return 2, entry.starts_on or dt.date.max, entry.title or "", entry.id or ""


def alike_days(day_minutes: Mapping[str, int | None]) -> list[tuple[str, str, int | None]]:
    """A week's time as runs of days that hold the same: ``[("mon", "fri", 60), ("sat", "sun", 120)]``. A day the
    mapping leaves out is in none of them."""
    runs: list[tuple[str, str, int | None]] = []
    for before, code in zip((None, *WEEKDAY_CODES), WEEKDAY_CODES, strict=False):
        if code not in day_minutes:
            continue
        minutes = day_minutes[code]
        if runs and runs[-1][1] == before and runs[-1][2] == minutes:
            runs[-1] = (runs[-1][0], code, minutes)
        else:
            runs.append((code, code, minutes))
    return runs


def time_text(minutes: int | None) -> str:
    """A day's time as the athlete reads it: "2 h", "1:30 h", "45 min", "not set"."""
    if minutes is None:
        return "not set"
    hours, rest = divmod(minutes, 60)
    if not hours:
        return f"{rest} min"
    return f"{hours}:{rest:02d} h" if rest else f"{hours} h"


def week_text(day_minutes: Mapping[str, int | None], say: Callable[[int | None], str] = time_text) -> str:
    """A week's time as the athlete reads it: "Mon to Fri 1 h, Sat and Sun 2:30 h"; ``say`` words one day's."""
    def days(first: str, last: str) -> str:
        names = [WEEKDAY_ABBRS[i] for i in range(WEEKDAY_INDEX[first], WEEKDAY_INDEX[last] + 1)]
        return names[0] if len(names) == 1 else f"{names[0]} {'and' if len(names) == 2 else 'to'} {names[-1]}"

    return ", ".join(f"{days(first, last)} {say(minutes)}" for first, last, minutes in alike_days(day_minutes))
