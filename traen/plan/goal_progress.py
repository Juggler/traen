"""What a goal's measures say since the goal began, read off its stamps: pure, over the stored values.

Every revision of an item stores its measures as they stood then (``plan_item_revisions.measures``). The first
revision that names a measure, with the same arguments, is where the goal began for it; a change of the arguments
begins anew. The brief (``traen.coach.items.brief``) and the Plan screen (``traen.pages.dashboard.item_measures``)
both read a goal's beginning here, so they never differ on it.

A value never says a goal is reached or on track. What this module does say is when a value's evidence is from:
a best set, a threshold or a weighing no newer than the goal's beginning says nothing of what happened since
(E-S322).
"""

from __future__ import annotations

import datetime as dt
import re
from collections.abc import Iterable, Sequence
from typing import NamedTuple

from traen.plan.dates import week_monday


def exercise_name(text: str) -> str:
    """An exercise's id or name as it is compared: lower case, its words alone (``pull_up`` is ``Pull-up``)."""
    return " ".join(re.sub(r"[\W_]+", " ", text.casefold()).split())


def _day(value: object) -> dt.date | None:
    try:
        return dt.date.fromisoformat(str(value)[:10]) if value else None
    except ValueError:
        return None


# ── where a goal began ───────────────────────────────────────────────────────


class Began(NamedTuple):
    """Where a goal began for one measure: the ``day`` of the first stamp that names it, and the first value that
    was there to print (``value``, stamped on ``value_day``), both None when none was."""

    day: dt.date
    value: dict | None
    value_day: dt.date | None


def began(stamps: Iterable[dict], ref: dict) -> Began | None:
    """Where the goal of ``stamps`` (its revisions' stamps, oldest first) began for ``ref``; None when no stamp
    names it."""
    first: dt.date | None = None
    for stamp in stamps:
        day = _day(stamp.get("athlete_today"))
        pair = next((p for p in stamp.get("values") or [] if p.get("ref") == ref), None)
        if pair is None or day is None:
            continue
        first = first or day
        if (pair.get("value") or {}).get("available"):
            return Began(first, pair["value"], day)
    return Began(first, None, None) if first is not None else None


#: The day a value's evidence is from, by measure: the last day that could have changed it. A measure left out is of
#: a week or an activity it names, so it has no "since".
_EVIDENCE = {
    "threshold": lambda v: v.get("source_date"),
    "w_per_kg": lambda v: max(filter(None, ((v.get("threshold") or {}).get("source_date"),
                                            (v.get("weight") or {}).get("last_reading"))), default=None),
    "body_weight": lambda v: (v.get("window") or {}).get("last_reading"),
    "best_effort": lambda v: v.get("activity_day"),
    "longest_session": lambda v: (v.get("by_distance" if v.get("primary") == "distance" else "by_duration")
                                  or {}).get("day"),
    "exercise_best": lambda v: v["sessions"][-1]["day"] if v.get("sessions") else None,
    "checkin_answers": lambda v: v["answers"][-1]["answer_date"] if v.get("answers") else None,
    "hrv_7d": lambda v: v.get("as_of"),
    "resting_hr": lambda v: (v.get("latest") or {}).get("day"),
}


def evidence_day(value: dict | None) -> dt.date | None:
    """The day of the evidence behind a printed value; None when it has none, or is of a fixed week or activity."""
    if not value or not value.get("available"):
        return None
    of = _EVIDENCE.get(value.get("measure"))
    return _day(of(value)) if of is not None else None


def nothing_newer(value: dict | None, since: dt.date) -> bool:
    """Whether ``value`` rests on evidence no newer than ``since``, so it says nothing of the time after."""
    day = evidence_day(value)
    return day is not None and day <= since


# ── sessions a week ──────────────────────────────────────────────────────────


def weeks_since(value: dict, since: dt.date | None) -> list[dict]:
    """The whole weeks of a ``weekly_sessions`` value that began on or after ``since``, oldest first; every one with
    no ``since``."""
    return [week for week in value.get("whole") or [] if since is None or week_monday(week["iso_week"]) >= since]


def kept(weeks: Sequence[dict]) -> int:
    return sum(week["reads"] == "kept" for week in weeks)


#: The weeks that did not hold their number are named, the newest this many.
WEEKS_NAMED = 6


def _count(n: int, one: str) -> str:
    return f"{n} {one}" if n == 1 else f"{n} {one}s"


def _why(week: dict, at_least: int) -> str:
    """A week that was not kept, with what stood beside it. A planned week below the number is the plan's doing."""
    planned = week.get("planned")
    said = [f"{week['iso_week']} {week['reads']}"]
    if week.get("untraced"):
        said.append(f"{week['untraced']} planned with no trace")
    if week.get("not_done"):
        said.append(f"{week['not_done']} planned, not done")
    if week.get("ill_days"):
        said.append(_count(week["ill_days"], "ill day"))
    if planned is None:
        said.append("no plan stored")
    elif planned < at_least:
        said.append(f"plan held {planned}")
    return ", ".join(said)


def weekly_text(value: dict, since: dt.date | None = None, *, short: bool = False) -> str:
    """A ``weekly_sessions`` value in words, over its whole weeks since ``since``: how many held the number and,
    unless ``short``, each week's days, sessions and minutes, what stood beside the weeks that did not, and this
    week so far."""
    weeks, at_least = weeks_since(value, since), value["at_least"]
    parts: list[str] = []
    if not weeks:
        parts.append("no whole week since the goal began")
    else:
        unknown = sum(week["reads"] == "unknown" for week in weeks)
        parts.append(f"{kept(weeks)} of {_count(len(weeks), 'whole week')} held at least "
                     f"{_count(at_least, value['per'])}"
                     + (f", {unknown} unknown" if unknown else ""))
    if short:
        return parts[0]
    if weeks:
        parts.append(f"from {weeks[0]['iso_week']} days {' '.join(str(w['days']) for w in weeks)}, "
                     f"sessions {' '.join(str(w['sessions']) for w in weeks)}, "
                     f"minutes {' '.join(str(w['minutes']) for w in weeks)}")
        parts += [_why(week, at_least) for week in weeks if week["reads"] != "kept"][-WEEKS_NAMED:]
    if (now := value.get("running")) is not None:
        parts.append(f"this week so far {_count(now['days'], 'day')}, {_count(now['sessions'], 'session')}")
    if value.get("store_read") is False:
        parts.append("illness and reviews not read")
    return "; ".join(parts)


# ── the best logged of one exercise ──────────────────────────────────────────


def set_text(best: dict) -> str:
    """One logged set: ``7 reps``, ``5 kg added × 4``, ``60 kg × 5``, ``8 reps with 15 kg help``, ``45 s``."""
    load = f"{best['load']:g} {best['unit'] or ''}".strip() if best.get("load") else None
    side = {"each_side": " each side", "alternating": " in all, alternating"}.get(best.get("side"), "")
    form = best["form"]
    if form == "hold":
        return f"{best['seconds']:g} s{side}" + (f" with {load}" if load else "")
    if form == "added":
        return f"{load} added × {best['reps']}{side}"
    if form == "external":
        return f"{load} × {best['reps']}{side}"
    reps = f"{_count(best['reps'], 'rep')}{side}"
    if form == "assisted":
        return f"{reps} with {load or 'an unlogged amount of'} help"
    return reps


def _rank(best: dict) -> tuple[float, ...]:
    """A set's place among the sets of its form and side, as the printer ranks one day's
    (``traen.analytics.goal_measures``)."""
    load = (best.get("load") or 0) * (0.4536 if best.get("unit") == "lb" else 1)
    if best["form"] == "hold":
        return (best["seconds"],)
    if best["form"] == "body_weight":
        return (best["reps"],)
    if best["form"] == "assisted":
        return (-load if best.get("load") else float("-inf"), best["reps"])
    return (load, best["reps"])


#: The order the forms are named in: the least help last.
_FORMS = ("assisted", "body_weight", "added", "external", "hold")


class BestSet(NamedTuple):
    day: dt.date
    best: dict


def bests_since(value: dict, since: dt.date | None) -> list[BestSet]:
    """The best set of each form and side an ``exercise_best`` value logged after ``since`` (every one with none),
    the latest day of equal ones."""
    found: dict[tuple[str, str], BestSet] = {}
    for session in value.get("sessions") or []:
        day = _day(session["day"])
        if since is not None and day <= since:
            continue
        for best in session["bests"]:
            key = (best["form"], best["side"])
            if key not in found or _rank(best) >= _rank(found[key].best):
                found[key] = BestSet(day, best)
    return [found[key] for key in sorted(found, key=lambda k: (_FORMS.index(k[0]), k[1]))]


#: The latest logged days a value names beside its best: a fall is read off two of them, never one (E-S322).
LATEST_SHOWN = 3


def _left(best: dict) -> str:
    left = best.get("reps_left")
    said = [] if left is None else ["5 or more left" if left >= 5 else f"{left:g} left"]
    return "".join(f", {word}" for word in [*said, *(["ticked as planned"] if best.get("ticked") else [])])


def exercise_text(value: dict, since: dt.date | None = None, *, short: bool = False) -> str:
    """An ``exercise_best`` value in words, over the days logged after ``since``: each form's best with its day, how
    many days that is and, unless ``short``, the latest days and what is not on record."""
    days = [s for s in value.get("sessions") or [] if since is None or _day(s["day"]) > since]
    parts: list[str] = []
    if not days:
        parts.append("not logged since the goal began")
    else:
        found = bests_since(value, since)
        parts.append("best " + (" and ".join(
            f"{set_text(b.best)} ({b.day.isoformat()}{_left(b.best)})" for b in found) or "not stated in reps"))
        parts.append(f"logged on {_count(len(days), 'day')}")
        latest = [s for s in days if s["bests"]][-LATEST_SHOWN:]
        if len(days) > 1 and latest and not short:
            parts.append("latest " + ", ".join(
                f"{s['day'][5:]} {' and '.join(set_text(b) for b in s['bests'])}" for s in latest))
    if short:
        return "; ".join(parts)
    if value.get("without_log"):
        parts.append(f"{_count(value['without_log'], 'strength session')} in the 84 days with no set log")
    if (one := value.get("one_rep_max")) is not None:
        parts.append(f"one rep max about {one['estimate']:g} {one['unit']} ({one['low']:g} to {one['high']:g})")
    return "; ".join(parts)
