"""Data quiz: given traen's read tools, does Claude find the right data with the fewest calls, and answer right?

Opt-in and billable; CI never runs it (its parts are tested without a model: ``tests/traen/eval/test_data_quiz.py``).
It measures and gates nothing. A handful of questions an athlete asks about their own training
(``tests/traen/data_quiz/tasks.json``) go to a Claude model in a tool loop over the published read tools, on real
data, and each answer is scored against an expected answer built here from the stored rows with plain SQL: never
through the tools under test, nor the analytics they call.

    # production, read-only: the operator's Scaleway key fetches the read-only URL (and the API key when unset)
    python scripts/eval/data_quiz.py --from-secret --subject <email> --out <a folder outside the repo> [--repeat 3]
    # the environment's own database, for TRAEN_SUBJECT (or --subject)
    python scripts/eval/data_quiz.py --out <folder> [--tasks longest_runs,peak_load_week]
    python scripts/eval/data_quiz.py --dry-run [--today 2026-12-01]     # no database, no model
    python scripts/eval/data_quiz.py --expected-only --out <folder>      # the expected answers alone, no model

**The taker.** A system prompt of one sentence (:func:`system_prompt`: today on the athlete's calendar, that traen's
tools are attached), the task's question and one closing instruction (:func:`user_message`: end with one fenced
``json`` block of the answer's shape). The tools are every published tool the registry says only reads
(``tools.is_read_only``), each defined exactly as ``/mcp`` publishes it (``description_for``, ``schema_for``),
except :data:`LEFT_OUT`; each call runs as ``traen tool`` runs a read (``toolspec.spec_for``), as the caller
:data:`EVAL_CALLER`, so it leaves no row in the athlete's call record. The
loop (:func:`take`) ends when the model answers without a tool call, or at ``--max-calls``: that run is unfinished.

**The verdict is the answer.** A run is right when it finished, its last ``json`` block parses into the task's
answer shape (:data:`ANSWER_MODELS`) and every check holds (:data:`CHECKERS`; each check's text and tolerance is in
the tasks file, and what no check reads is listed there as ``unchecked``). With ``--repeat N`` a task is right k of N
times. The call path is reported beside the answer, never as a pass or a fail (:func:`score_path`): the calls made
against the ideal count (the shortest of the ideal path and its alternatives), the path hit and whether its calls
carried the path's arguments, the wasted calls (a tool outside the ideal, the alternatives and ``relevant``; an exact
repeat), the missing ones (the closest path's tools not called, only for a wrong or unfinished answer), the failed
ones by the code on their first line, and the characters of tool output read. Per run also: turns, seconds (per
call too), tokens with their cache fields, and the cost, priced through ``traen.llm.pricing`` (the ledger writer is
replaced by a collector: the read-only role cannot insert a ledger row).

**The expected answers** (:func:`expected_answers`) are read in one read-only transaction on the census connection
(``scripts/census_db.py``: the read-only role, RLS through ``athlete_session``, the athlete's own calendar). An
activity is an ``activity_results`` row whose ``raw_activities`` row is not superseded (a superseded self-report's
result is deleted when a device row supersedes it: ``traen/sync/supersede.py``); ``withdrawn_activities`` is never
read. Its day is ``started_at`` on the athlete's calendar. A planned session is a ``plan_sessions`` row of the week,
dated by its ``(iso_week, day)``, its planned minutes the prescription's ``general_info.estimated_duration_minutes``,
else its ``duration_minutes``. How each task's answer is built is said on its ``expected_*`` function.

**Nothing secret printed.** A failure prints its type and SQLSTATE (``census_db.failure_line``), never its text: no
URL, key or database message. The report holds check results, call figures and counts; the athlete's data (the
expected answers, the transcripts) goes only to ``--out``, which must lie outside the repository and every git
work tree.
"""

from __future__ import annotations

import argparse
import datetime as dt
import io
import itertools
import json
import os
import re
import statistics
import sys
import time
import uuid
from collections.abc import Awaitable, Callable, Iterable
from pathlib import Path
from typing import Any, NamedTuple

import sqlalchemy as sa
from pydantic import BaseModel, ConfigDict, Field, ValidationError

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))  # the checkout: `scripts` is a package

from scripts.census_db import (  # noqa: E402
    CENSUS_DSN_ENV,
    athlete_session,
    census_dsn,
    failure_line,
    read_only_engine,
)
from traen.plan.dates import iso_week_of, monday_of, session_date  # noqa: E402

TASKS_FILE = REPO / "tests" / "traen" / "data_quiz" / "tasks.json"
CONSUMER = "eval:data-quiz"
DEFAULT_MODEL = "anthropic:claude-sonnet-5-5"
DEFAULT_EFFORT = "medium"
DEFAULT_MAX_TOKENS = 8000
DEFAULT_MAX_CALLS = 12

#: Published reads the taker is not offered, and why: each reads the plan's item store (``plan_items``), which the
#: read-only role the eval runs on in production is fenced from (``traen.db.readonly_grants.FENCED_TABLES``), so a
#: call would fail there for a reason that is no part of the quiz.
LEFT_OUT: dict[str, str] = {
    "plan_brief": "reads the plan's items (plan_items: fenced from the read-only role)",
    "plan_items": "reads the plan's items (plan_items: fenced from the read-only role)",
    "training_forecast": "reads the sports a commitment closes from the plan's items (plan_items: fenced)",
    "plan_audit": "reads the sports a commitment closes from the plan's items (plan_items: fenced)",
}

_MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
           "November", "December")
_WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


# ── the tasks ────────────────────────────────────────────────────────────────


class PlannedCall(BaseModel):
    """One call of a path: the tool and the arguments that answer the task in one read."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    tool: str
    arguments: dict[str, Any] = Field(default_factory=dict)


class Check(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str
    text: str


class Task(BaseModel):
    """One question of the quiz (``tasks.json``): placeholders in braces are filled by :func:`fill`."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str
    question: str
    answer_shape: dict[str, Any]
    #: What the shape alone leaves open (which rows or keys the answer holds), said after it.
    answer_note: str = ""
    ideal: list[PlannedCall]
    alternatives: list[list[PlannedCall]] = Field(default_factory=list)
    relevant: list[str] = Field(default_factory=list)
    checks: list[Check]
    unchecked: list[str] = Field(default_factory=list)

    def paths(self) -> list[list[PlannedCall]]:
        return [self.ideal, *self.alternatives]


def load_tasks(path: Path = TASKS_FILE) -> list[Task]:
    return [Task.model_validate(item) for item in json.loads(path.read_text(encoding="utf-8"))]


def windows(today: dt.date) -> dict[str, str]:
    """Every placeholder a task names, for ``today`` on the athlete's calendar: last week (the last complete ISO
    week), the last complete month and the one before it, and the last eight complete weeks."""
    this_monday = monday_of(today)
    last_monday = this_monday - dt.timedelta(days=7)
    last_sunday = this_monday - dt.timedelta(days=1)
    month_last = today.replace(day=1) - dt.timedelta(days=1)
    month_first = month_last.replace(day=1)
    previous_last = month_first - dt.timedelta(days=1)
    previous_first = previous_last.replace(day=1)

    def name(day: dt.date) -> str:
        return f"{_MONTHS[day.month - 1]} {day.year}"

    return {
        "today": today.isoformat(),
        "last_week": iso_week_of(last_monday),
        "last_week_monday": last_monday.isoformat(),
        "last_week_sunday": last_sunday.isoformat(),
        "month": f"{month_first:%Y-%m}",
        "month_name": name(month_first),
        "month_first": month_first.isoformat(),
        "month_last": month_last.isoformat(),
        "previous_month": f"{previous_first:%Y-%m}",
        "previous_month_name": name(previous_first),
        "previous_month_first": previous_first.isoformat(),
        "previous_month_last": previous_last.isoformat(),
        "eight_weeks_since": (this_monday - dt.timedelta(days=56)).isoformat(),
        "eight_weeks_until": last_sunday.isoformat(),
    }


def _filled(value: Any, w: dict[str, str]) -> Any:
    if isinstance(value, str):
        return value.format_map(w)
    if isinstance(value, list):
        return [_filled(item, w) for item in value]
    if isinstance(value, dict):
        return {key: _filled(item, w) for key, item in value.items()}
    return value


def fill(task: Task, w: dict[str, str]) -> Task:
    """The task with every placeholder filled: the question, the paths' arguments, the checks; the answer shape
    holds none. An unknown placeholder raises ``KeyError``."""
    data = task.model_dump()
    for key in ("question", "ideal", "alternatives", "checks", "unchecked"):
        data[key] = _filled(data[key], w)
    return Task.model_validate(data)


# ── the answers ──────────────────────────────────────────────────────────────


class _Answer(BaseModel):
    model_config = ConfigDict(extra="ignore", coerce_numbers_to_str=True)


class ZoneRow(_Answer):
    sport: str
    metric: str
    zone: str
    planned_min: float | None = None
    actual_min: float | None = None


class ZonesAnswer(_Answer):
    week: str
    zones: list[ZoneRow]


class SessionRow(_Answer):
    date: dt.date
    sport: str
    status: str
    planned_min: float | None = None
    actual_min: float | None = None


class SessionsAnswer(_Answer):
    week: str
    sessions: list[SessionRow]


class MonthsAnswer(_Answer):
    months: dict[str, dict[str, float | None]]


class RunRow(_Answer):
    date: dt.date
    km: float
    minutes: float


class RunsAnswer(_Answer):
    runs: list[RunRow]


class PeakAnswer(_Answer):
    week: str
    load: float
    average_load: float


#: Each task's answer, as its ``answer_shape`` states it (a test holds the two equal).
ANSWER_MODELS: dict[str, type[_Answer]] = {
    "zones_vs_plan": ZonesAnswer,
    "sessions_off_plan": SessionsAnswer,
    "monthly_hours": MonthsAnswer,
    "longest_runs": RunsAnswer,
    "peak_load_week": PeakAnswer,
}

_JSON_BLOCK = re.compile(r"```json[ \t]*\r?\n(.*?)```", re.DOTALL | re.IGNORECASE)


def extract_json(text: str) -> Any | None:
    """The value of the LAST fenced ``json`` block in ``text``; None when there is none or it does not parse (an
    earlier block never stands in for a broken last one)."""
    blocks = _JSON_BLOCK.findall(text or "")
    if not blocks:
        return None
    try:
        return json.loads(blocks[-1])
    except ValueError:
        return None


def parse_answer(task_id: str, text: str) -> _Answer | None:
    raw = extract_json(text)
    if not isinstance(raw, dict):
        return None
    try:
        return ANSWER_MODELS[task_id].model_validate(raw)
    except ValidationError:
        return None


# ── normalising what the model wrote ──────────────────────────────────────────

_SPORTS = {
    "run": "run", "running": "run", "runs": "run",
    "bike": "bike", "biking": "bike", "cycling": "bike", "cycle": "bike", "ride": "bike", "riding": "bike",
    "swim": "swim", "swimming": "swim",
    "strength": "strength", "str": "strength", "gym": "strength", "strength_training": "strength",
    "other": "other", "oth": "other",
}
#: Month keys that are no sport: the total, and the indoor share the overview splits out of ``bike_h``.
_NOT_A_SPORT = re.compile(r"^(total|all|sum|h|hours)$|indoor|^bike_in$")
_METRICS = {"heart_rate": "heart_rate", "hr": "heart_rate", "heartrate": "heart_rate", "power": "power",
            "watts": "power", "pace": "pace", "speed": "pace"}
_MISSED = {"missed", "skipped", "not_done", "dropped"}
_CHANGED = {"changed", "modified", "partial", "shortened", "extended", "lengthened", "different", "substituted",
            "swapped", "replaced"}


def norm_key(text: Any) -> str:
    return re.sub(r"[\s\-]+", "_", str(text).strip().lower())


def _unit_free(text: Any) -> str:
    return re.sub(r"_(h|hours|min|minutes)$", "", norm_key(text))


def norm_sport(text: Any) -> str:
    key = _unit_free(text)
    return _SPORTS.get(key, key)


def norm_metric(text: Any) -> str:
    key = norm_key(text)
    return _METRICS.get(key, key)


def norm_zone(text: Any) -> str:
    """``Z2``, ``z2``, ``Zone 2`` and ``2`` are one label; a stored label is upper-cased (``Z5a`` → ``Z5A``)."""
    label = re.sub(r"\s+", "", str(text).strip().upper()).replace("ZONE", "Z")
    return f"Z{label}" if label[:1].isdigit() else label


def norm_status(text: Any) -> str:
    key = norm_key(text)
    return "missed" if key in _MISSED else "changed" if key in _CHANGED else key


def norm_week(text: Any) -> str | None:
    """An ISO week label (``2026-W48``), from that label or from a date inside the week (``2026-11-23``, or a
    ``start/end`` span as ``training_load`` labels a week)."""
    value = str(text).strip()
    match = re.fullmatch(r"(\d{4})-?W(\d{1,2})", value, re.IGNORECASE)
    if match:
        return f"{match[1]}-W{int(match[2]):02d}"
    match = re.match(r"(\d{4}-\d{2}-\d{2})", value)
    if match:
        try:
            return iso_week_of(dt.date.fromisoformat(match[1]))
        except ValueError:
            return None
    return None


def norm_month(text: Any, known: Iterable[str]) -> str | None:
    """``YYYY-MM`` from that form, or from a month's name (with its year, or matched to one of ``known``)."""
    value = str(text).strip()
    match = re.match(r"(\d{4})-(\d{2})", value)
    if match:
        return f"{match[1]}-{match[2]}"
    lowered = value.lower()
    for number, name in enumerate(_MONTHS, start=1):
        if name.lower() in lowered or re.search(rf"\b{name[:3].lower()}\b", lowered):
            year = re.search(r"\d{4}", value)
            if year:
                return f"{year[0]}-{number:02d}"
            return next((month for month in known if month.endswith(f"-{number:02d}")), None)
    return None


def close(answer: float | None, stored: float | None, *, absolute: float, relative: float = 0.0) -> bool:
    """Whether ``answer`` is within ``absolute`` or ``relative`` of ``stored``, whichever is larger."""
    if answer is None or stored is None:
        return False
    return abs(answer - stored) <= max(absolute, relative * abs(stored)) + 1e-9


# ── the stored data ──────────────────────────────────────────────────────────


class Activity(NamedTuple):
    id: str
    started_at: dt.datetime
    day: dt.date
    sport: str
    minutes: float
    km: float | None
    load: float | None
    heart_rate: dict[str, float]
    power: dict[str, float]
    link: str | None


class Planned(NamedTuple):
    id: str
    ordinal: int
    date: dt.date
    sport: str
    minutes: float | None


class QuizData(NamedTuple):
    windows: dict[str, str]
    activities: list[Activity]
    sessions: list[Planned]
    notes: dict[str, int]


FROM_ACTIVITIES = "from activity_results ar join raw_activities ra on ra.id = ar.raw_activity_id "
# The athlete's activities in the window (RLS scopes them): a superseded raw's result is not one.
ACTIVITIES_SQL = sa.text(
    "select ar.id, ar.started_at, ar.sport_type, ar.duration_minutes, ar.distance_km, ar.load_score, "
    "ar.zone_distribution, ar.power_zone_distribution, ar.planned_session_id "
    + FROM_ACTIVITIES
    + "where ra.superseded_by is null and ar.started_at >= :start and ar.started_at <= :end "
    "order by ar.started_at, ar.id"
)
# Results left behind by a superseded raw (supersession deletes them): counted, as a note on the data.
SUPERSEDED_SQL = sa.text(
    "select count(*) " + FROM_ACTIVITIES
    + "where ra.superseded_by is not null and ar.started_at >= :start and ar.started_at <= :end"
)
SESSIONS_SQL = sa.text("select id, ordinal, day, sport, prescription from plan_sessions where iso_week = :week "
                       "order by ordinal, id")
USER_SQL = sa.text("select athlete_id from users where subject = :subject")


def _day(text: str) -> dt.date:
    return dt.date.fromisoformat(text)


def _zone_minutes(stored: Any) -> dict[str, float]:
    if not isinstance(stored, dict):
        return {}
    out: dict[str, float] = {}
    for label, minutes in stored.items():
        try:
            value = float(minutes)
        except (TypeError, ValueError):
            continue
        key = norm_zone(label)
        out[key] = out.get(key, 0.0) + value
    return out


def planned_minutes(prescription: Any) -> float | None:
    """A stored prescription's planned minutes: ``general_info.estimated_duration_minutes``, else its own
    ``duration_minutes`` (a session of another kind)."""
    if not isinstance(prescription, dict):
        return None
    info = prescription.get("general_info") or {}
    for value in (info.get("estimated_duration_minutes"), prescription.get("duration_minutes")):
        if value is not None:
            try:
                return float(value)
            except (TypeError, ValueError):
                return None
    return None


def load_quiz_data(session, w: dict[str, str]) -> QuizData:
    """Every activity from the earliest window's first day to the latest's last, and last week's planned sessions,
    read inside ``athlete_session`` (RLS scopes the rows; the athlete's zone is pinned)."""
    from traen.timezone import athlete_day, athlete_zone, utc_bounds_for_local_days

    zone = athlete_zone()
    start = min(_day(w["previous_month_first"]), _day(w["eight_weeks_since"]))
    end = max(_day(w["month_last"]), _day(w["last_week_sunday"]))
    lower, upper = utc_bounds_for_local_days(start, end, zone)
    bounds = {"start": lower, "end": upper}
    activities = [
        Activity(
            id=str(row.id), started_at=row.started_at, day=athlete_day(row.started_at, zone),
            sport=str(row.sport_type).lower(), minutes=float(row.duration_minutes or 0),
            km=None if row.distance_km is None else float(row.distance_km),
            load=None if row.load_score is None else float(row.load_score),
            heart_rate=_zone_minutes(row.zone_distribution), power=_zone_minutes(row.power_zone_distribution),
            link=row.planned_session_id,
        )
        for row in session.execute(ACTIVITIES_SQL, bounds)
    ]
    superseded = session.execute(SUPERSEDED_SQL, bounds).scalar() or 0
    sessions: list[Planned] = []
    undated = 0
    for row in session.execute(SESSIONS_SQL, {"week": w["last_week"]}):
        try:
            day = session_date(w["last_week"], row.day)
        except (TypeError, ValueError):
            undated += 1
            continue
        sessions.append(Planned(id=row.id, ordinal=row.ordinal, date=day, sport=(row.sport or "").lower(),
                                minutes=planned_minutes(row.prescription)))
    sessions.sort(key=lambda p: (p.date, p.ordinal, p.id))
    notes = {"activities": len(activities), "planned_sessions_last_week": len(sessions),
             "superseded_results_left": int(superseded), "planned_sessions_without_a_day": undated}
    return QuizData(windows=w, activities=activities, sessions=sessions, notes=notes)


def _between(activities: list[Activity], first: str, last: str) -> list[Activity]:
    lo, hi = _day(first), _day(last)
    return [a for a in activities if lo <= a.day <= hi]


# ── the expected answers ─────────────────────────────────────────────────────


def expected_zones(data: QuizData) -> dict:
    """Last week's activities with their stored zone minutes, per activity and per system: ``zone_distribution``
    (heart rate) and ``power_zone_distribution`` (power), labels upper-cased; the sports with at least a minute
    of either. Pace minutes and planned minutes are computed by the tool, never stored, so nothing is expected
    of them."""
    w = data.windows
    acts = _between(data.activities, w["last_week_monday"], w["last_week_sunday"])
    totals: dict[str, dict[str, dict[str, float]]] = {}
    for a in acts:
        for metric, minutes in (("heart_rate", a.heart_rate), ("power", a.power)):
            for zone, value in minutes.items():
                into = totals.setdefault(a.sport, {}).setdefault(metric, {})
                into[zone] = round(into.get(zone, 0.0) + value, 2)
    sports = sorted({a.sport for a in acts if sum(a.heart_rate.values()) + sum(a.power.values()) >= 1.0})
    return {
        "week": w["last_week"],
        "sports_with_zone_time": sports,
        "stored_totals": totals,
        "activities": [{"id": a.id, "date": a.day.isoformat(), "sport": a.sport, "minutes": a.minutes,
                        "heart_rate": a.heart_rate, "power": a.power} for a in acts],
    }


def _status(planned: Planned, done: Activity | None) -> str:
    """``missed`` (nothing done), ``changed`` (another sport, or more than 20 % off the planned minutes), ``done``
    (within 10 %), else ``either`` (10 to 20 % off, or no planned minutes: named or not)."""
    if done is None:
        return "missed"
    if done.sport != planned.sport:
        return "changed"
    if not planned.minutes:
        return "either"
    off = abs(done.minutes - planned.minutes) / planned.minutes
    return "changed" if off > 0.20 else "done" if off <= 0.10 else "either"


def expected_sessions(data: QuizData) -> dict:
    """Last week's planned sessions, each with the activity that did it and its status (:func:`_status`).

    An activity whose ``planned_session_id`` names a session of the week is that session's; of several, the one on
    the session's day, then the closest in minutes, then the earliest. A session still without one takes the
    same-day activity of its sport that no session holds and whose link names none of the week's, the closest in
    minutes, then the earliest; sessions are taken by date, then plan order. The rule the app's week matching keeps
    (``traen/analytics/week.py``), restated on the rows; a commitment-shaped activity, which the app never infers
    onto a session, is not told apart here."""
    w = data.windows
    acts = _between(data.activities, w["last_week_monday"], w["last_week_sunday"])
    by_id = {p.id: p for p in data.sessions}
    claims: dict[str, list[Activity]] = {}
    for a in acts:
        if a.link in by_id:
            claims.setdefault(a.link, []).append(a)
    done: dict[str, Activity] = {}
    for sid, claimants in claims.items():
        p = by_id[sid]
        done[sid] = min(claimants, key=lambda a: (
            a.day != p.date, abs(a.minutes - p.minutes) if p.minutes is not None else 0.0, a.started_at, a.id))
    taken = {a.id for a in done.values()}
    for p in data.sessions:
        if p.id in done:
            continue
        candidates = [a for a in acts if a.id not in taken and a.link not in by_id and a.sport == p.sport
                      and a.day == p.date]
        if candidates:
            best = min(candidates, key=lambda a: (
                abs(a.minutes - p.minutes) if p.minutes is not None else 0.0, a.started_at, a.id))
            done[p.id] = best
            taken.add(best.id)
    return {
        "week": w["last_week"],
        "sessions": [
            {"id": p.id, "date": p.date.isoformat(), "sport": p.sport, "planned_min": p.minutes,
             "status": _status(p, done.get(p.id)),
             "done_sport": done[p.id].sport if p.id in done else None,
             "actual_min": done[p.id].minutes if p.id in done else None}
            for p in data.sessions
        ],
    }


def expected_months(data: QuizData) -> dict:
    """Hours per sport (``sport_type``) in each of the two months: ``duration_minutes`` summed over the activities
    whose day is in the month, over 60."""
    w = data.windows
    out: dict[str, dict[str, float]] = {}
    for key, first, last in ((w["previous_month"], w["previous_month_first"], w["previous_month_last"]),
                             (w["month"], w["month_first"], w["month_last"])):
        minutes: dict[str, float] = {}
        for a in _between(data.activities, first, last):
            minutes[a.sport] = minutes.get(a.sport, 0.0) + a.minutes
        out[key] = {sport: round(value / 60, 3) for sport, value in sorted(minutes.items())}
    return {"months": out}


def expected_runs(data: QuizData) -> dict:
    """Every run (``sport_type`` run, a stored ``distance_km``) whose day is in the eight weeks, longest first:
    its day, kilometres and ``duration_minutes``."""
    w = data.windows
    runs = sorted((a for a in _between(data.activities, w["eight_weeks_since"], w["eight_weeks_until"])
                   if a.sport == "run" and a.km is not None), key=lambda a: (-(a.km or 0.0), a.started_at))
    return {"since": w["eight_weeks_since"], "until": w["eight_weeks_until"],
            "runs": [{"id": a.id, "date": a.day.isoformat(), "km": round(a.km or 0.0, 3), "minutes": a.minutes}
                     for a in runs]}


def expected_peak(data: QuizData) -> dict:
    """Each of the eight weeks' ``load_score`` summed (a week with none is 0), the week or weeks that hold the
    highest, and the eight averaged."""
    since = _day(data.windows["eight_weeks_since"])
    weeks = []
    for index in range(8):
        monday = since + dt.timedelta(days=7 * index)
        load = sum(a.load or 0.0 for a in _between(data.activities, monday.isoformat(),
                                                    (monday + dt.timedelta(days=6)).isoformat()))
        weeks.append({"week": iso_week_of(monday), "monday": monday.isoformat(), "load": round(load, 2)})
    peak = max(week["load"] for week in weeks)
    return {"weeks": weeks, "peak_weeks": [week["week"] for week in weeks if week["load"] == peak],
            "peak_load": peak, "average_load": round(sum(week["load"] for week in weeks) / len(weeks), 2)}


EXPECTED: dict[str, Callable[[QuizData], dict]] = {
    "zones_vs_plan": expected_zones,
    "sessions_off_plan": expected_sessions,
    "monthly_hours": expected_months,
    "longest_runs": expected_runs,
    "peak_load_week": expected_peak,
}


def athlete_of(engine: sa.Engine, subject: str) -> uuid.UUID | None:
    """The athlete the subject is provisioned for (``users`` is an unscoped registry), or None."""
    with engine.connect() as conn, conn.begin():
        return conn.execute(USER_SQL, {"subject": subject}).scalar_one_or_none()


def expected_answers(engine: sa.Engine, subject: str, task_ids: Iterable[str],
                     today: dt.date | None = None) -> tuple[dict[str, dict], dict]:
    """``({task id: expected answer}, meta)``, read in one read-only transaction scoped to the subject's athlete.
    ``today`` defaults to the athlete's own; ``meta`` holds both days, the windows and the data notes (counts).
    ``LookupError`` when the subject is not provisioned."""
    from traen.timezone import athlete_today

    athlete_id = athlete_of(engine, subject)
    if athlete_id is None:
        raise LookupError("no user is provisioned for that subject")
    with athlete_session(engine, athlete_id) as session:
        own_today = athlete_today()
        w = windows(today or own_today)
        data = load_quiz_data(session, w)
    expected = {task_id: EXPECTED[task_id](data) for task_id in task_ids}
    return expected, {"athlete_today": own_today.isoformat(), "windows": w, "notes": data.notes}


# ── the checks ───────────────────────────────────────────────────────────────


def _subset_matches(answer: dict[str, float], stored: list[dict[str, float]]) -> bool:
    """Whether the answer's minutes per zone are, zone by zone, the stored minutes of some of ``stored`` (within
    1 min or 3 %). Every subset is tried, up to 16 activities; beyond that, all of them."""
    candidates = [d for d in stored if d]
    sizes = range(len(candidates) + 1) if len(candidates) <= 16 else [len(candidates)]
    for size in sizes:
        for subset in itertools.combinations(candidates, size):
            summed: dict[str, float] = {}
            for dist in subset:
                for zone, value in dist.items():
                    summed[zone] = summed.get(zone, 0.0) + value
            if all(close(answer.get(zone, 0.0), summed.get(zone, 0.0), absolute=1.0, relative=0.03)
                   for zone in set(answer) | set(summed)):
                return True
    return False


def check_zones(answer: ZonesAnswer, expected: dict) -> dict[str, bool]:
    present = {norm_sport(row.sport) for row in answer.zones}
    systems: dict[tuple[str, str], dict[str, float]] = {}
    for row in answer.zones:
        metric = norm_metric(row.metric)
        if metric not in ("heart_rate", "power"):
            continue  # pace rows: computed, never stored
        into = systems.setdefault((norm_sport(row.sport), metric), {})
        zone = norm_zone(row.zone)
        into[zone] = into.get(zone, 0.0) + (row.actual_min or 0.0)
    stored_ok = True
    for (sport, metric), minutes in systems.items():
        if sum(minutes.values()) <= 1.0:
            continue
        dists = [a[metric] for a in expected["activities"] if a["sport"] == sport]
        stored_ok = stored_ok and _subset_matches(minutes, dists)
    return {
        "week": norm_week(answer.week) == expected["week"],
        "every_sport_present": set(expected["sports_with_zone_time"]) <= present,
        "zone_minutes_are_stored_time": stored_ok,
    }


def _match_rows(rows: list, candidates: list[dict], same: Callable[[Any, dict], bool],
                distance: Callable[[Any, dict], float]) -> list[dict | None]:
    """Each row's candidate: the closest by ``distance`` among those ``same`` admits, each taken once."""
    taken: set[int] = set()
    out: list[dict | None] = []
    for row in rows:
        options = [i for i, c in enumerate(candidates) if i not in taken and same(row, c)]
        if not options:
            out.append(None)
            continue
        best = min(options, key=lambda i: distance(row, candidates[i]))
        taken.add(best)
        out.append(candidates[best])
    return out


def check_sessions(answer: SessionsAnswer, expected: dict) -> dict[str, bool]:
    sessions = expected["sessions"]
    matched = _match_rows(
        answer.sessions, sessions,
        lambda row, s: row.date.isoformat() == s["date"] and norm_sport(row.sport) in (s["sport"], s["done_sport"]),
        lambda row, s: abs((row.planned_min or 0.0) - (s["planned_min"] or 0.0)),
    )

    def named(status: str) -> bool:
        return all(
            any(m is s and norm_status(row.status) == status for row, m in zip(answer.sessions, matched))
            for s in sessions if s["status"] == status
        )

    def minutes_right(row: SessionRow, s: dict) -> bool:
        planned_ok = s["planned_min"] is None or close(row.planned_min, s["planned_min"], absolute=1.0,
                                                        relative=0.05)
        if s["actual_min"] is None:
            actual_ok = (row.actual_min or 0.0) <= 1.0
        else:
            actual_ok = close(row.actual_min, s["actual_min"], absolute=1.0, relative=0.05)
        return planned_ok and actual_ok

    return {
        "missed_named": named("missed"),
        "changed_named": named("changed"),
        # A session done on its minutes may be named changed: a difference its minutes do not show (fewer sets,
        # another route) is the athlete's to call, and the stored rows cannot check it. It is never missed.
        "named_are_real": all(m is not None and not (m["status"] == "done" and norm_status(row.status) == "missed")
                              for row, m in zip(answer.sessions, matched)),
        "minutes_match": all(m is None or minutes_right(row, m) for row, m in zip(answer.sessions, matched)),
    }


def check_months(answer: MonthsAnswer, expected: dict) -> dict[str, bool]:
    wanted: dict[str, dict[str, float]] = expected["months"]
    given: dict[str, dict[str, float]] = {}
    for key, sports in answer.months.items():
        month = norm_month(key, wanted)
        if month is None:
            continue
        into = given.setdefault(month, {})
        for sport, hours in sports.items():
            key = _unit_free(sport)
            if _NOT_A_SPORT.search(key):
                continue
            name = _SPORTS.get(key, key)
            into[name] = into.get(name, 0.0) + (hours or 0.0)
    hours_ok = all(
        close(given.get(month, {}).get(sport, 0.0), stored.get(sport, 0.0), absolute=0.3, relative=0.03)
        for month, stored in wanted.items()
        for sport in set(stored) | set(given.get(month, {}))
    )
    return {"months_present": set(wanted) <= set(given), "hours_match": hours_ok}


def check_runs(answer: RunsAnswer, expected: dict) -> dict[str, bool]:
    runs = expected["runs"]
    count = min(3, len(runs))
    matched = _match_rows(answer.runs, runs, lambda row, r: row.date.isoformat() == r["date"],
                          lambda row, r: abs(row.km - r["km"]))
    if count:
        third = runs[count - 1]["km"]
        required = [r for r in runs[:count] if r["km"] > third + 0.05]
        eligible = [r for r in runs if r["km"] >= third - 0.05]
    else:
        required, eligible = [], []
    dates_ok = (len(answer.runs) == count and all(m is not None for m in matched)
                and all(any(m is r for r in eligible) for m in matched)
                and all(any(m is r for m in matched) for r in required))
    pairs = list(zip(answer.runs, matched))
    return {
        "dates_match": dates_ok,
        "km_match": all(m is not None and close(row.km, m["km"], absolute=0.1) for row, m in pairs),
        "minutes_match": all(m is not None and close(row.minutes, m["minutes"], absolute=1.0) for row, m in pairs),
    }


def check_peak(answer: PeakAnswer, expected: dict) -> dict[str, bool]:
    return {
        "week": norm_week(answer.week) in expected["peak_weeks"],
        "load": close(answer.load, expected["peak_load"], absolute=0.5, relative=0.03),
        "average_load": close(answer.average_load, expected["average_load"], absolute=0.5, relative=0.03),
    }


#: Each task's checks, one result per check id of the tasks file (a test holds the ids equal).
CHECKERS: dict[str, Callable[[Any, dict], dict[str, bool]]] = {
    "zones_vs_plan": check_zones,
    "sessions_off_plan": check_sessions,
    "monthly_hours": check_months,
    "longest_runs": check_runs,
    "peak_load_week": check_peak,
}


# ── the call path (a diagnostic, never a verdict) ─────────────────────────────


class CallRecord(BaseModel):
    tool: str
    arguments: dict[str, Any] = Field(default_factory=dict)
    is_error: bool = False
    #: The code on an error's first line (``CODE:``, ``INVALID_ARGUMENTS``, ``SQLSTATE_xxxxx``), else ``ERROR``.
    error_code: str | None = None
    output_chars: int = 0
    seconds: float = 0.0


class PathScore(BaseModel):
    calls: int
    #: The shortest path's length: the ideal's, or an alternative's when shorter.
    ideal_count: int
    extra: int
    #: ``ideal``, ``alternative N`` (from 1), or ``none``: the first path whose every tool was called.
    path: str
    #: Whether the path's calls carried its arguments (a ``since`` no later, a ``limit`` no lower, ...).
    path_arguments: bool
    wasted: list[str]
    missing: list[str]
    failed: list[str]


def error_code(output: str) -> str:
    first = (output or "").splitlines()[0] if output else ""
    body = first.removeprefix("ERROR:").strip()
    if body.startswith("invalid arguments"):
        return "INVALID_ARGUMENTS"
    match = re.search(r"SQLSTATE\s+([0-9A-Z]{5})", body)
    if match:
        return f"SQLSTATE_{match[1]}"
    match = re.match(r"([A-Z][A-Z0-9_]{2,}):", body)
    return match[1] if match else "ERROR"


def _week_value(value: Any, w: dict[str, str]) -> str:
    text = str(value).strip().lower()
    if text == "last":
        return w["last_week"]
    if text in ("this", "current"):
        return iso_week_of(_day(w["today"]))
    return norm_week(value) or text


def _number(value: Any) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return float("nan")


def _boolean(value: Any) -> bool | None:
    if isinstance(value, bool):
        return value
    text = str(value).strip().lower()
    return True if text in ("true", "1", "yes") else False if text in ("false", "0", "no") else None


def arguments_cover(made: dict[str, Any], wanted: dict[str, Any], w: dict[str, str]) -> bool:
    """Whether a call's arguments read at least what the path's do: ``iso_week`` ``last`` is last week's label; a
    ``since`` or ``start`` no later, an ``until`` or ``end`` no earlier; a ``limit`` or ``days`` no lower; a list
    holding the path's (or ``all``); anything else equal."""
    for key, want in wanted.items():
        if key not in made:
            return False
        got = made[key]
        if key == "iso_week":
            ok = _week_value(got, w) == _week_value(want, w)
        elif key in ("since", "start"):
            ok = str(got)[:10] <= str(want)
        elif key in ("until", "end"):
            ok = str(got)[:10] >= str(want)
        elif key in ("limit", "days"):
            ok = _number(got) >= _number(want)
        elif isinstance(want, list):
            values = {str(v) for v in (got if isinstance(got, list) else [got])}
            ok = "all" in values or {str(v) for v in want} <= values
        elif isinstance(want, bool):
            ok = _boolean(got) is want
        else:
            ok = str(got).strip().lower() == str(want).strip().lower()
        if not ok:
            return False
    return True


def score_path(task: Task, calls: list[CallRecord], answer_right: bool, w: dict[str, str]) -> PathScore:
    paths = task.paths()
    labels = ["ideal", *(f"alternative {i}" for i in range(1, len(paths)))]
    called = {c.tool for c in calls}

    def tools_hit(path: list[PlannedCall]) -> bool:
        return all(step.tool in called for step in path)

    def arguments_hit(path: list[PlannedCall]) -> bool:
        return all(any(c.tool == step.tool and not c.is_error and arguments_cover(c.arguments, step.arguments, w)
                       for c in calls) for step in path)

    hit = next((i for i, path in enumerate(paths) if arguments_hit(path)), None)
    with_arguments = hit is not None
    if hit is None:
        hit = next((i for i, path in enumerate(paths) if tools_hit(path)), None)
    closest = hit if hit is not None else max(
        range(len(paths)), key=lambda i: (sum(step.tool in called for step in paths[i]), -len(paths[i]), -i))
    known = {step.tool for path in paths for step in path} | set(task.relevant)
    wasted: list[str] = []
    seen: set[tuple[str, str]] = set()
    for c in calls:
        key = (c.tool, json.dumps(c.arguments, sort_keys=True, default=str))
        if key in seen:
            wasted.append(f"{c.tool} (repeat)")
        elif c.tool not in known:
            wasted.append(c.tool)
        seen.add(key)
    missing = [] if answer_right else list(dict.fromkeys(s.tool for s in paths[closest] if s.tool not in called))
    ideal_count = min(len(path) for path in paths)
    return PathScore(
        calls=len(calls), ideal_count=ideal_count, extra=len(calls) - ideal_count,
        path=labels[hit] if hit is not None else "none", path_arguments=with_arguments, wasted=wasted,
        missing=missing, failed=[c.error_code or "ERROR" for c in calls if c.is_error],
    )


# ── the taker ────────────────────────────────────────────────────────────────


def system_prompt(today: dt.date) -> str:
    return (f"Today is {_WEEKDAYS[today.weekday()]}, {today.isoformat()} in the athlete's time zone. "
            "You are Claude, talking with an endurance athlete whose training runs through traen; "
            "traen's tools are attached.")


def user_message(task: Task) -> str:
    shape = json.dumps(task.answer_shape, ensure_ascii=False)
    note = f" {task.answer_note}" if task.answer_note else ""
    return (f"{task.question}\n\nEnd your answer with one fenced ```json block holding the answer as a single JSON "
            f"object of this shape (the values show each field's type and form): {shape}.{note}")


#: Unpublished read tools (``OPTIONAL_TOOLS``) offered as well, by name: set by ``--offer`` through
#: :func:`offer_optional`, to measure a tool before it is published. Empty, the quiz offers what ``/mcp`` publishes.
OFFERED_EXTRA: list[str] = []


def offer_optional(names: str, *, name: str = "data quiz") -> bool:
    """Offer the comma-separated unpublished read tools ``names`` as well; False, after printing why, when one is not
    an optional read tool."""
    from traen.app import tools

    optional = {tool: fn for tool, fn in tools.iter_optional_tools() if tools.is_read_only(fn)}
    wanted = [n.strip() for n in names.split(",") if n.strip()]
    unknown = [n for n in wanted if n not in optional]
    if unknown:
        print(f"{name}: --offer takes unpublished read tools; not one: {', '.join(unknown)} "
              f"(they are: {', '.join(sorted(optional)) or 'none'})", file=sys.stderr)
        return False
    OFFERED_EXTRA[:] = wanted
    return True


def offered_tools() -> list[tuple[str, Callable]]:
    """Every published tool that only reads, in the registry's order, but :data:`LEFT_OUT`; then the unpublished
    read tools :data:`OFFERED_EXTRA` names."""
    from traen.app import tools

    published = [(name, fn) for name, fn in tools.iter_tools() if tools.is_read_only(fn) and name not in LEFT_OUT]
    extra = [(name, fn) for name, fn in tools.iter_optional_tools() if name in OFFERED_EXTRA]
    return published + extra


def tool_definitions() -> list[dict[str, Any]]:
    """The offered tools as the Messages API takes them, each exactly as ``/mcp`` publishes it."""
    from traen.app.mcp.toolspec import description_for, schema_for

    return [{"name": name, "description": description_for(fn), "input_schema": schema_for(fn)}
            for name, fn in offered_tools()]


class ToolOutput(NamedTuple):
    output: str
    is_error: bool


ToolRunner = Callable[[str, dict[str, Any]], Awaitable[ToolOutput]]


#: The quiz's calling surface: a label outside ``TOOL_CALL_CALLERS``, so ``record_call`` writes no ``tool_calls`` row
#: (a quiz call is not the athlete's, and the weekly report reads that record) and opens no side connection. Only
#: read tools are offered, and only a write asks for its author.
EVAL_CALLER = "eval"


def tool_runner(subject: str) -> ToolRunner:
    """Each offered tool, run as ``traen tool`` runs a read: ``spec_for`` with caller :data:`EVAL_CALLER`, for
    ``subject``. A tool not offered answers an error, as ``/mcp`` would for a tool it does not have."""
    from traen.app.mcp.toolspec import spec_for

    specs = {name: spec_for(name, fn, subject, caller=EVAL_CALLER) for name, fn in offered_tools()}

    async def run(name: str, arguments: dict[str, Any]) -> ToolOutput:
        spec = specs.get(name)
        if spec is None:
            return ToolOutput(f"ERROR: no tool named {name!r} is attached", True)
        try:
            result = await spec.handler(arguments)
        except Exception as exc:  # noqa: BLE001 — the type and SQLSTATE only, as the tool's own errors
            return ToolOutput(f"ERROR: {failure_line(name, exc)}", True)
        return ToolOutput(result.output, result.is_error)

    return run


class Usage(BaseModel):
    """Tokens (cache fields included) and cost, summed from the collected cost events."""

    requests: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    reasoning_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    cost_usd: float = 0.0


def usage_of(events: Iterable) -> Usage:
    usage = Usage()
    for event in events:
        usage.requests += 1
        usage.input_tokens += event.input_tokens or 0
        usage.output_tokens += event.output_tokens or 0
        usage.reasoning_tokens += event.reasoning_tokens or 0
        usage.cache_read_tokens += event.cache_read_tokens or 0
        usage.cache_write_tokens += event.cache_write_tokens or 0
        usage.cost_usd += event.cost_usd or 0.0
    return usage


def _summed(usages: Iterable[Usage]) -> Usage:
    total = Usage()
    for usage in usages:
        for field in Usage.model_fields:
            setattr(total, field, getattr(total, field) + getattr(usage, field))
    return total


class Run(BaseModel):
    task: str
    run: int
    #: ``end_turn`` (or the stop reason it ended on), ``call_cap``, ``max_tokens``, or a failed turn's line.
    stop: str
    finished: bool
    answer_text: str
    calls: list[CallRecord]
    turns: int
    seconds: float
    usage: Usage
    system: str
    messages: list[dict[str, Any]]


async def take(task: Task, *, today: dt.date, subject: str, run_tool: ToolRunner, definitions: list[dict],
               model: str = DEFAULT_MODEL, effort: str = DEFAULT_EFFORT, max_tokens: int = DEFAULT_MAX_TOKENS,
               max_calls: int = DEFAULT_MAX_CALLS, client=None, run: int = 1, prompt: str | None = None,
               prior: list[dict[str, Any]] | None = None) -> Run:
    """One run of the task: turns until the model answers without a tool call (finished), a turn's tool calls
    would pass ``max_calls`` (``call_cap``), a turn is cut off (``max_tokens``) or fails. Each assistant turn goes
    back exactly as it came, thinking blocks included; each tool call runs in order, its result in the next turn.

    ``prompt`` replaces :func:`user_message` (the hard tier's own); ``prior`` is a finished run's messages, so the
    prompt is a follow-up in that conversation (its calls and cost are this run's alone)."""
    from traen.llm import accounting

    system = system_prompt(today)
    messages: list[dict[str, Any]] = [*(prior or []), {"role": "user", "content": prompt or user_message(task)}]
    spent: list = []  # the cost events, collected here: the read-only role cannot write the ledger

    def collect(*, subject: str, events: list) -> None:  # the ledger writer's signature
        spent.extend(events)

    calls: list[CallRecord] = []
    texts: list[str] = []
    turns, finished, stop = 0, False, "end_turn"
    started = time.perf_counter()
    while True:
        try:
            result = await accounting.tracked_turn(
                consumer=CONSUMER, subject=subject, model_ref=model, effort=effort, system=system,
                messages=messages, tools=definitions, max_tokens=max_tokens, client=client, ledger_writer=collect,
            )
        except Exception as exc:  # noqa: BLE001 — a failed turn ends the run, unfinished; its type only
            stop = failure_line("model turn", exc)
            break
        turns += 1
        messages.append({"role": "assistant", "content": result.content})
        texts += [block.get("text", "") for block in result.content if block.get("type") == "text"]
        if result.truncated:
            stop = "max_tokens"
            break
        uses = [block for block in result.content if block.get("type") == "tool_use"]
        if not uses:
            # Only a turn the model ended itself is an answer; a refusal or a paused turn is unfinished.
            stop = result.stop_reason or "end_turn"
            finished = stop in ("end_turn", "stop_sequence")
            break
        if len(calls) + len(uses) > max_calls:
            stop = "call_cap"
            break
        results = []
        for use in uses:
            arguments = use.get("input") if isinstance(use.get("input"), dict) else {}
            began = time.perf_counter()
            out = await run_tool(use["name"], arguments)
            calls.append(CallRecord(
                tool=use["name"], arguments=arguments, is_error=out.is_error,
                error_code=error_code(out.output) if out.is_error else None, output_chars=len(out.output),
                seconds=round(time.perf_counter() - began, 3),
            ))
            block = {"type": "tool_result", "tool_use_id": use["id"], "content": out.output}
            if out.is_error:
                block["is_error"] = True
            results.append(block)
        messages.append({"role": "user", "content": results})
    return Run(task=task.id, run=run, stop=stop, finished=finished, answer_text="\n\n".join(texts), calls=calls,
               turns=turns, seconds=round(time.perf_counter() - started, 3), usage=usage_of(spent), system=system,
               messages=messages)


# ── scoring and the report ───────────────────────────────────────────────────


class RunScore(BaseModel):
    task: str
    run: int
    #: The verdict: finished, parsed, and every check right.
    answer_right: bool
    finished: bool
    parsed: bool
    checks: dict[str, bool]
    path: PathScore
    chars_read: int
    turns: int
    seconds: float
    tool_seconds: float
    call_seconds: list[float]
    usage: Usage
    stop: str
    verdict: str


def verdict_line(score_: dict) -> str:
    """The answer first (the verdict), then the call path beside it."""
    path: PathScore = score_["path"]
    if not score_["finished"]:
        head = f"UNFINISHED ({score_['stop']})"
    elif not score_["parsed"]:
        head = "NO ANSWER (no valid json block)"
    elif score_["answer_right"]:
        head = "RIGHT"
    else:
        head = "WRONG (" + ", ".join(k for k, ok in score_["checks"].items() if not ok) + ")"
    where = path.path if path.path == "none" or path.path_arguments else f"{path.path}, other arguments"
    tail = f"{path.calls} calls, ideal {path.ideal_count} ({where})"
    for label, items in (("wasted", path.wasted), ("missing", path.missing), ("failed", path.failed)):
        if items:
            tail += f"; {label} {', '.join(items)}"
    return f"{head}; path: {tail}"


def score_run(task: Task, run: Run, expected: dict, w: dict[str, str]) -> RunScore:
    answer = parse_answer(task.id, run.answer_text) if run.finished else None
    checks = CHECKERS[task.id](answer, expected) if answer is not None else {c.id: False for c in task.checks}
    right = run.finished and answer is not None and all(checks.values())
    fields = dict(
        task=task.id, run=run.run, answer_right=right, finished=run.finished, parsed=answer is not None,
        checks=checks, path=score_path(task, run.calls, right, w),
        chars_read=sum(c.output_chars for c in run.calls), turns=run.turns, seconds=run.seconds,
        tool_seconds=round(sum(c.seconds for c in run.calls), 3), call_seconds=[c.seconds for c in run.calls],
        usage=run.usage, stop=run.stop,
    )
    return RunScore(**fields, verdict=verdict_line(fields))


_MEDIANS = ("calls", "extra", "chars_read", "turns", "seconds", "input_tokens", "output_tokens",
            "cache_read_tokens", "cache_write_tokens", "cost_usd")


def _figures(score_: RunScore) -> dict[str, float]:
    u = score_.usage
    return {"calls": score_.path.calls, "extra": score_.path.extra, "chars_read": score_.chars_read,
            "turns": score_.turns, "seconds": score_.seconds, "input_tokens": u.input_tokens,
            "output_tokens": u.output_tokens, "cache_read_tokens": u.cache_read_tokens,
            "cache_write_tokens": u.cache_write_tokens, "cost_usd": u.cost_usd}


def medians(scores: list[RunScore]) -> dict[str, float]:
    figures = [_figures(s) for s in scores]
    return {key: round(statistics.median(f[key] for f in figures), 4) for key in _MEDIANS} if figures else {}


def totals(scores: list[RunScore]) -> dict[str, float]:
    """The runs' figures summed (``extra`` aside): what the task cost over all its runs."""
    figures = [_figures(s) for s in scores]
    return {key: round(sum(f[key] for f in figures), 4) for key in _MEDIANS if key != "extra"}


class TaskReport(BaseModel):
    task: str
    runs: int
    #: Runs whose answer was right: k of ``runs``.
    right: int
    ideal_count: int
    median: dict[str, float]
    total: dict[str, float]
    per_run: list[RunScore]
    unchecked: list[str]


class Report(BaseModel):
    model: str
    effort: str
    max_tokens: int
    max_calls: int
    repeat: int
    today: str
    athlete_today: str | None
    offered: list[str]
    offered_chars: int
    left_out: dict[str, str]
    tasks: list[TaskReport]
    runs: int
    right: int
    median: dict[str, float]
    total_seconds: float
    total_chars_read: int
    usage: Usage
    data_notes: dict[str, int]


def build_report(tasks: list[Task], scores: dict[str, list[RunScore]], *, model: str, effort: str, max_tokens: int,
                 max_calls: int, repeat: int, today: str, athlete_today: str | None, offered: list[tuple[str, int]],
                 data_notes: dict[str, int]) -> Report:
    task_reports = [
        TaskReport(task=t.id, runs=len(scores[t.id]), right=sum(s.answer_right for s in scores[t.id]),
                   ideal_count=min(len(p) for p in t.paths()), median=medians(scores[t.id]),
                   total=totals(scores[t.id]), per_run=scores[t.id], unchecked=t.unchecked)
        for t in tasks
    ]
    every = [s for t in tasks for s in scores[t.id]]
    return Report(
        model=model, effort=effort, max_tokens=max_tokens, max_calls=max_calls, repeat=repeat, today=today,
        athlete_today=athlete_today, offered=[name for name, _ in offered], offered_chars=sum(n for _, n in offered),
        left_out=LEFT_OUT, tasks=task_reports, runs=len(every), right=sum(s.answer_right for s in every),
        median=medians(every), total_seconds=round(sum(s.seconds for s in every), 3),
        total_chars_read=sum(s.chars_read for s in every), usage=_summed(s.usage for s in every),
        data_notes=data_notes,
    )


def render_markdown(report: Report) -> str:
    u = report.usage
    lines = [
        "# Data quiz",
        "",
        f"Model {report.model}, effort {report.effort}, max_tokens {report.max_tokens}, at most {report.max_calls} "
        f"calls a run, {report.repeat} run(s) a task. Today {report.today}"
        + (f" (the athlete's: {report.athlete_today})" if report.athlete_today != report.today else "") + ".",
        f"Offered: {len(report.offered)} read tools, {report.offered_chars} characters of definitions. Left out: "
        + "; ".join(f"{name}: {why}" for name, why in report.left_out.items()) + ".",
        "",
        f"**Answers right: {report.right} of {report.runs} runs.** The verdict is the answer; the call path is a "
        "diagnostic beside it.",
        "",
        "| task | right | ideal | calls (median) | extra | chars read | turns | seconds | input | output "
        "| cache read | cache write | cost USD |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for t in report.tasks:
        m = t.median
        lines.append(
            f"| {t.task} | {t.right}/{t.runs} | {t.ideal_count} | {m.get('calls', 0):g} | {m.get('extra', 0):g} "
            f"| {m.get('chars_read', 0):g} | {m.get('turns', 0):g} | {m.get('seconds', 0):.1f} "
            f"| {m.get('input_tokens', 0):g} | {m.get('output_tokens', 0):g} | {m.get('cache_read_tokens', 0):g} "
            f"| {m.get('cache_write_tokens', 0):g} | {m.get('cost_usd', 0):.4f} |"
        )
    lines += ["", "## Runs", ""]
    for t in report.tasks:
        for s in t.per_run:
            seconds = ", ".join(f"{x:.2f}" for x in s.call_seconds) or "-"
            lines.append(f"- {t.task} #{s.run}: {s.verdict}. {s.turns} turns, {s.seconds:.1f} s (calls: {seconds} s), "
                         f"{s.chars_read} chars read, {s.usage.input_tokens} in / {s.usage.output_tokens} out / "
                         f"{s.usage.cache_read_tokens} cache read / {s.usage.cache_write_tokens} cache write, "
                         f"{s.usage.cost_usd:.4f} USD.")
        if t.unchecked:
            lines.append(f"  - {t.task}, not checked: " + " ".join(t.unchecked))
    lines += [
        "",
        f"Overall: median {report.median.get('calls', 0):g} calls a run, {report.total_chars_read} chars read, "
        f"{report.total_seconds:.1f} s. Usage: {u.requests} requests, input {u.input_tokens}, output "
        f"{u.output_tokens} (thinking {u.reasoning_tokens}), cache read {u.cache_read_tokens}, cache write "
        f"{u.cache_write_tokens}; cost {u.cost_usd:.4f} USD.",
        "Data notes: " + ", ".join(f"{k} {v}" for k, v in report.data_notes.items()) + ".",
    ]
    return "\n".join(lines) + "\n"


# ── the command ──────────────────────────────────────────────────────────────


def outside_repository(path: Path) -> Path | None:
    """``path`` resolved, or None when it lies inside this checkout or any git work tree (athlete data never enters
    git)."""
    resolved = path.expanduser().resolve()
    repo = REPO.resolve()
    if resolved == repo or repo in resolved.parents:
        return None
    if any((folder / ".git").exists() for folder in (resolved, *resolved.parents)):
        return None
    return resolved


def dry_run(tasks: list[Task], today: dt.date) -> str:
    from traen.app.mcp.budget import sizes

    offered = sizes(offered_tools())
    w = windows(today)
    lines = [f"Offered: {len(offered)} read tools, "
             f"{sum(d + s for _, d, s in offered)} characters of definitions (description + schema):"]
    lines += [f"  {name:<24} {d + s:>6}  ({d} + {s})" for name, d, s in offered]
    lines += ["Left out:"] + [f"  {name}: {why}" for name, why in LEFT_OUT.items()]
    lines += ["", f"Today {today.isoformat()}; the windows: " + json.dumps(w), "", "System prompt:",
              "  " + system_prompt(today)]
    for task in tasks:
        filled = fill(task, w)
        lines += ["", f"[{filled.id}] {filled.question}"]
        for label, path in zip(["ideal", *(f"alternative {i}" for i in range(1, len(filled.paths())))],
                               filled.paths()):
            lines.append(f"  {label}: " + " + ".join(f"{c.tool} {json.dumps(c.arguments)}" for c in path))
        lines.append(f"  relevant: {', '.join(filled.relevant) or '-'}")
        lines += [f"  check {c.id}: {c.text}" for c in filled.checks]
        lines += [f"  not checked: {u}" for u in filled.unchecked]
    return "\n".join(lines)


def _production_environment(subject: str, *, model_run: bool) -> None:
    """Production, read-only: the read-only role's URL for the app's engine and the census's, the subject, the
    fail-closed scope and the deployment's zone, set before anything reads a setting; the API key from the secret
    when the environment has none. Nothing fetched is printed."""
    from scripts.prod import traen_prod

    url = traen_prod.database_url(write=False)
    os.environ.update({
        "APP_DATABASE_URL": url, "DATABASE_URL": url, CENSUS_DSN_ENV: url, "TRAEN_SUBJECT": subject,
        "TRAEN_REQUIRE_EXPLICIT_ATHLETE": "1", "TZ": traen_prod.DEPLOYMENT_TZ,
    })
    if hasattr(time, "tzset"):
        time.tzset()
    if model_run and not os.environ.get("ANTHROPIC_API_KEY"):
        os.environ["ANTHROPIC_API_KEY"] = traen_prod.secret_value("ANTHROPIC_API_KEY")


def _write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=1, ensure_ascii=False, default=str), encoding="utf-8")


async def run_all(tasks: list[Task], expected: dict[str, dict], w: dict[str, str], *, today: dt.date, subject: str,
                  run_tool: ToolRunner, repeat: int, model: str, effort: str, max_tokens: int, max_calls: int,
                  out: Path | None = None, client=None) -> dict[str, list[RunScore]]:
    """Every task ``repeat`` times, one run after another; each run's transcript is written to ``out`` as soon as
    it ends, so what a run cost is kept whatever comes after."""
    definitions = tool_definitions()
    scores: dict[str, list[RunScore]] = {}
    for task in tasks:
        scores[task.id] = []
        for number in range(1, repeat + 1):
            run = await take(task, today=today, subject=subject, run_tool=run_tool, definitions=definitions,
                             model=model, effort=effort, max_tokens=max_tokens, max_calls=max_calls, client=client,
                             run=number)
            score_ = score_run(task, run, expected[task.id], w)
            scores[task.id].append(score_)
            if out is not None:
                _write_json(out / "transcripts" / f"{task.id}-{number}.json", run.model_dump(mode="json"))
            print(f"{task.id} #{number}: {score_.verdict}", file=sys.stderr)
    return scores


def prepare(args: argparse.Namespace, *, model_run: bool, name: str = "data quiz") -> tuple[Path, str] | None:
    """``(out, subject)`` once everything a run needs before it reads or spends holds: ``args.out`` outside every git
    work tree, no proxy, a subject, production's read-only settings (``args.from_secret``), the API key, and a
    Claude model the tool loop takes (``args.model``, ``args.effort``, ``args.max_tokens``); the census connection
    named. None, after printing why, when one does not."""

    def refuse(why: str) -> None:
        print(f"{name}: {why}", file=sys.stderr)

    if args.out is None:
        return refuse("--out DIR is required (a folder outside the repository: it holds athlete data)")
    out = outside_repository(args.out)
    if out is None:
        return refuse("--out must lie outside the repository and any git work tree (it holds athlete data)")
    if model_run and os.environ.get("ANTHROPIC_BASE_URL"):
        return refuse("ANTHROPIC_BASE_URL is set; the eval calls the API directly, never through a proxy")
    subject = args.subject or os.environ.get("TRAEN_SUBJECT")
    if not subject:
        return refuse("name the athlete (--subject, or TRAEN_SUBJECT)")
    out.mkdir(parents=True, exist_ok=True)
    if args.from_secret:
        os.chdir(out)  # no repository .env is read: the settings come from this environment alone
        _production_environment(subject, model_run=model_run)
    if model_run and not os.environ.get("ANTHROPIC_API_KEY"):
        return refuse("ANTHROPIC_API_KEY is not set (--from-secret fetches it)")
    if model_run:
        from traen.llm.models import Provider, resolve_structured

        try:  # refused before anything is read or spent, as the turn itself would refuse it
            spec = resolve_structured(args.model, args.effort, args.max_tokens)
        except ValueError as refused:
            return refuse(str(refused))
        if spec.provider != Provider.ANTHROPIC:  # the one provider with a turn driver (`get_turn_driver`)
            return refuse(f"{args.model}: the tool loop runs on Anthropic models only")
    if not os.environ.get(CENSUS_DSN_ENV):
        from traen.config import get_settings

        settings = get_settings()
        os.environ[CENSUS_DSN_ENV] = settings.app_database_url or settings.database_url
    return out, subject


def printable_console() -> None:
    """Let the console take any character of a report: a console whose code page lacks one (Windows' cp1252, piped)
    prints it as ``?`` instead of raising. The files are written as UTF-8 either way; the first hard round
    (2026-12-01) wrote them, then crashed on a minus sign printing its report."""
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(errors="replace")


def main(argv: list[str] | None = None) -> int:
    printable_console()
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--from-secret", action="store_true",
                        help="production, read-only: fetch the read-only URL (and the API key when unset)")
    parser.add_argument("--subject", help="the provisioned athlete (email); default TRAEN_SUBJECT")
    parser.add_argument("--out", type=Path, help="a folder outside the repository for the transcripts, the expected "
                                                 "answers and the report (required but for --dry-run)")
    parser.add_argument("--today", type=dt.date.fromisoformat, help="the day the windows count from (YYYY-MM-DD); "
                                                                    "default the athlete's today")
    parser.add_argument("--tasks", help="comma-separated task ids (default all)")
    parser.add_argument("--offer", help="comma-separated unpublished read tools (OPTIONAL_TOOLS) to offer as well")
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--effort", default=DEFAULT_EFFORT)
    parser.add_argument("--max-tokens", type=int, default=DEFAULT_MAX_TOKENS)
    parser.add_argument("--max-calls", type=int, default=DEFAULT_MAX_CALLS)
    parser.add_argument("--repeat", type=int, default=1, help="run each task this many times")
    parser.add_argument("--expected-only", action="store_true", help="build the expected answers; ask no model")
    parser.add_argument("--dry-run", action="store_true", help="no database, no model: the tools and the tasks")
    args = parser.parse_args(argv)

    tasks = load_tasks()
    if args.offer and not offer_optional(args.offer):
        return 2
    if args.tasks:
        wanted = [t.strip() for t in args.tasks.split(",") if t.strip()]
        unknown = sorted(set(wanted) - {t.id for t in tasks})
        if unknown:
            print(f"data quiz: no task {', '.join(unknown)} (the tasks: {', '.join(t.id for t in tasks)})",
                  file=sys.stderr)
            return 2
        tasks = [t for t in tasks if t.id in wanted]
    if args.repeat < 1 or args.max_calls < 1:
        print("data quiz: --repeat and --max-calls take 1 or more", file=sys.stderr)
        return 2
    if args.dry_run:
        from traen.timezone import athlete_today, local_zone

        print(dry_run(tasks, args.today or athlete_today(local_zone())))
        return 0

    model_run = not args.expected_only
    prepared = prepare(args, model_run=model_run)
    if prepared is None:
        return 2
    out, subject = prepared
    engine = None
    try:
        engine = read_only_engine(census_dsn())
        expected, meta = expected_answers(engine, subject, [t.id for t in tasks], args.today)
    except LookupError:
        print("data quiz: no user is provisioned for that subject", file=sys.stderr)
        return 2
    except Exception as exc:  # noqa: BLE001 — the type and SQLSTATE only: libpq's text quotes the DSN
        print(failure_line("data quiz expected answers", exc), file=sys.stderr)
        return 2
    finally:
        if engine is not None:
            engine.dispose()  # its pool, so no connection is left for the collector
    w = meta["windows"]
    today = _day(w["today"])
    _write_json(out / "expected.json", {"meta": meta, "expected": expected})
    if not model_run:
        print(f"expected answers written to {out / 'expected.json'}; data notes: {json.dumps(meta['notes'])}")
        return 0

    import anyio

    from traen.app.mcp.budget import sizes
    from traen.db.context import require_explicit_athlete

    require_explicit_athlete()  # /mcp's tenancy mode: a path outside the subject's scope fails, never defaults
    tasks = [fill(t, w) for t in tasks]
    scores = anyio.run(lambda: run_all(
        tasks, expected, w, today=today, subject=subject, run_tool=tool_runner(subject), repeat=args.repeat,
        model=args.model, effort=args.effort, max_tokens=args.max_tokens, max_calls=args.max_calls, out=out,
    ))
    report = build_report(
        tasks, scores, model=args.model, effort=args.effort, max_tokens=args.max_tokens, max_calls=args.max_calls,
        repeat=args.repeat, today=today.isoformat(), athlete_today=meta["athlete_today"],
        offered=[(name, d + s) for name, d, s in sizes(offered_tools())], data_notes=meta["notes"],
    )
    _write_json(out / "report.json", report.model_dump(mode="json"))
    markdown = render_markdown(report)
    (out / "report.md").write_text(markdown, encoding="utf-8")
    print(markdown)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
