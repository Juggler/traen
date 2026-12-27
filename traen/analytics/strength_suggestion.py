"""What the strength log offers for a set before it is lifted: the reps, seconds and load its form starts from, beside
the last time the exercise was done (WORKLOG D319, E-S309).

A suggestion is a start for the athlete's fingers, never a record: nothing is stored until they log the set, and the
form says what it will store. The plan leads. An exact target is offered as it stands; inside a planned range the same
set of last time is offered again, when it is no older than :data:`FRESH_DAYS` and met today's reps or seconds;
otherwise the easier record, so a tap nobody thought about can't claim progress nobody made. A bound the plan does not
give is never invented: that field starts empty.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Sequence
from typing import NamedTuple

from traen.analytics.strength_catalogue import kind_of
from traen.analytics.strength_execution import exact_value
from traen.analytics.strength_history import StrengthLog, exercise_key
from traen.schemas.strength import PERFORMED, StrengthSetActual, StrengthSetComparison, StrengthSetStart

#: How long last time's sets are offered again: strength holds about three weeks untrained (E-S300).
FRESH_DAYS = 21
#: What a warm-up's middle steps are rounded to: a pair of the smallest common plates.
_PLATES = {"kg": 2.5, "lb": 5.0}


class LastTime(NamedTuple):
    day: dt.date
    sets: list[StrengthSetActual]


def last_time(logs: Sequence[StrengthLog], rows: Sequence[StrengthSetComparison], *, before: dt.date,
              session_id: str | None) -> LastTime | None:
    """The newest day before ``before`` in ``logs`` (oldest first) with a set of the exercise ``rows`` plan done, and
    those sets, a missed one (0 reps) and one ticked without figures among them; ``session_id`` is the session they
    belong to, whose own log is not last time. A day's sets
    of the same program slot come first, else the same exercise's, a warm-up only for a warm-up: the two can share the
    exercise's id."""
    for log in reversed(logs):
        if log.day >= before or log.session_id == session_id:
            continue
        done = [value.done for value in log.sets if _same_measure(rows[0], value.done)]
        for same in (_same_slot, _same_exercise):
            found = [value for value in done if same(rows[0], value)]
            if found:
                place = (found[0].block_index, found[0].item_index)
                return LastTime(log.day, [v for v in found if (v.block_index, v.item_index) == place])
    return None


def set_starts(rows: Sequence[StrengthSetComparison], last: LastTime | None, *, day: dt.date) -> list[StrengthSetStart]:
    """What each planned set of one exercise starts from in a session on ``day``."""
    past = {value.set_index: value for value in last.sets} if last and (day - last.day).days <= FRESH_DAYS else {}
    newest = last.sets[-1] if past else None
    warm_up = bool(rows) and _warm_up(rows[0])
    return [
        _again(row, past.get(row.set_index, newest))
        or _planned(row, place / (len(rows) - 1) if warm_up and len(rows) > 1 else 0)
        for place, row in enumerate(rows)
    ]


def _warm_up(value: StrengthSetComparison | StrengthSetActual) -> bool:
    return kind_of(value.program_exercise_id, value.title).warm_up


def _same_slot(row: StrengthSetComparison, done: StrengthSetActual) -> bool:
    return row.prescription_id is not None and row.prescription_id == done.prescription_id


def _same_exercise(row: StrengthSetComparison, done: StrengthSetActual) -> bool:
    return exercise_key(row) == exercise_key(done) and _warm_up(row) == _warm_up(done)


def _same_measure(row: StrengthSetComparison, done: StrengthSetActual) -> bool:
    """A set done in the measure ``row`` is planned in."""
    return done.status in PERFORMED and (row.mode, row.load_unit, row.load_semantics, row.side) == (
        done.mode, done.load_unit, done.load_semantics, done.side)


def _again(row: StrengthSetComparison, past: StrengthSetActual | None) -> StrengthSetStart | None:
    """Last time's set again, its reps no more than today's plan asks. None when its figures are not known, its load is
    outside today's plan, or its reps or seconds were under it: a load they failed is not offered with an amount they
    did not get."""
    if past is None or not (past.actual_reps if row.mode == "reps" else past.actual_seconds):
        return None
    load, reps, seconds = past.actual_load, past.actual_reps, past.actual_seconds
    if load is None and row.load_semantics != "bodyweight":
        return None
    if load is not None and ((row.target_load_min is not None and load < row.target_load_min)
                             or (row.target_load_max is not None and load > row.target_load_max)):
        return None
    if row.mode == "time":
        if seconds < (row.target_seconds or 0):
            return None
        return StrengthSetStart(set_index=row.set_index, seconds=row.target_seconds or seconds, load=load)
    if reps < (row.target_reps_min or 0):
        return None
    return StrengthSetStart(set_index=row.set_index, reps=min(reps, row.target_reps_max or reps), load=load)


def _planned(row: StrengthSetComparison, along: float) -> StrengthSetStart:
    """The plan's own set. Of a load range the easiest load with the most reps, and ``along`` (0 to 1) a warm-up's sets
    from there to the hardest load with the fewest; at a fixed load the fewest reps of a range. The easiest load of an
    assisted lift is the most help."""
    easy, hard = row.target_load_min, row.target_load_max
    if row.load_semantics == "assistance":
        easy, hard = hard, easy
    few, many = row.target_reps_min, row.target_reps_max
    load, reps = exact_value(easy, hard), exact_value(few, many)
    if None not in (easy, hard) and load is None:
        load = easy + along * (hard - easy)
        if 0 < along < 1:
            step = _PLATES.get(row.load_unit, 1)
            load = round(load / step) * step
        if reps is None and None not in (few, many):
            reps = round(many - along * (many - few))
    elif reps is None and None not in (few, many):
        reps = few
    return StrengthSetStart(set_index=row.set_index, reps=reps, seconds=row.target_seconds, load=load)
