"""Data quiz, hard tier: six questions a coach's analyst asks of a season's data, and which gaps stop Claude answering.

Opt-in and billable; CI never runs it (its parts are tested without a model:
``tests/traen/eval/test_data_quiz_hard.py``). It measures and gates nothing. It reads athlete data as the data quiz
(``scripts/eval/data_quiz.py``) does, whose taker, tools, preconditions and production settings it reuses; ``--out``
lies outside every git work tree.

    # production, read-only: the operator's Scaleway key fetches the read-only URL (and the API key when unset)
    python scripts/eval/data_quiz_hard.py --from-secret --subject <email> --out <a folder outside the repo>
    python scripts/eval/data_quiz_hard.py --dry-run [--today 2026-12-01]     # no database, no model
    python scripts/eval/data_quiz_hard.py --facts-only --out <folder>         # the database facts alone, no model
    ... --tasks-file <held-out.json outside the repo>    # another set of questions in the same format
    ... --offer <tool>[,<tool>]                         # also offer unpublished read tools (OPTIONAL_TOOLS)

**The questions** (``tests/traen/data_quiz/hard_tasks.json``) are six of twenty an outside agent drafted for the
athlete (2026-12-01), adapted to what traen stores: training exposure, interval execution, cycling heart rate at
matched power, a swim set, the nights after demanding sessions, and a robustness check of the cycling answer, asked
as a follow-up in that run's conversation. Each carries the athlete's evidence instruction (:data:`EVIDENCE`), ends
as the data quiz's questions do (one ``json`` block of the answer's shape) and has its own call cap.

**The verdict has two halves.** The checks (:data:`CHECKERS`) hold what the answer states against facts built from
the stored rows with plain SQL (:func:`load_facts`; never through the tools under test), where a stored value can
settle it; a check the data cannot apply (no such session in the window) is ``None``, never a pass. A judge
(:func:`judge`: a Claude model, structured output) then reads the question, the answer, the calls made (tool,
arguments, size and error code, never their output), the checks, the facts and the task's note on what traen keeps
and shows, and grades the task's rubric. A run passes when every applicable check holds and the judge passes it.

**The gaps are the point.** The judge sorts every gap into one link of the athlete's diagnosis chain
(:data:`CATEGORIES`): absent in Garmin, not kept by traen, kept but not shown, shown but hard to retrieve, a
calculation missing, bad selection or interpretation, or too few comparable sessions (an honest limit, not a gap),
deciding from the task's note and the calls, never from the answer's own claim. The report counts them by cause.

**Cost** is the taker's and the judge's, priced as the data quiz prices it (collected, never written to the ledger);
no run starts once ``--budget`` USD is spent, and the report gives the cost of one round (each task once).
"""

from __future__ import annotations

import argparse
import datetime as dt
import decimal
import json
import statistics
import sys
import uuid
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from typing import Any, Literal, NamedTuple

import sqlalchemy as sa
from pydantic import BaseModel, ConfigDict, Field, ValidationError

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))  # the checkout: `scripts` is a package

from scripts.census_db import athlete_session, census_dsn, failure_line, read_only_engine  # noqa: E402
from scripts.eval import data_quiz as dq  # noqa: E402
from traen.plan.dates import monday_of  # noqa: E402

TASKS_FILE = REPO / "tests" / "traen" / "data_quiz" / "hard_tasks.json"
JUDGE_CONSUMER = "eval:data-quiz-judge"
DEFAULT_MAX_TOKENS = 16000
JUDGE_MODEL = dq.DEFAULT_MODEL
JUDGE_EFFORT = "high"
JUDGE_MAX_TOKENS = 12000
DEFAULT_BUDGET_USD = 6.0

#: The athlete's instruction, appended to every question (2026-12-01).
EVIDENCE = (
    "For every substantial finding, provide:\n"
    "1. The result, including its numerical magnitude where applicable.\n"
    "2. The activities, dates and sections used.\n"
    "3. The number of usable sessions or observations.\n"
    "4. The comparison or calculation method, including exclusions.\n"
    "5. What the finding helps the coach decide or investigate.\n"
    "6. Any missing information, distinguishing a tool limitation from a limitation of the recorded data where you "
    "can establish that distinction.\n"
    "Label device-recorded measurements, Garmin estimates, Traen calculations and model predictions clearly."
)

Category = Literal["absent_in_garmin", "not_kept", "kept_not_exposed", "exposed_hard_to_retrieve",
                   "calculation_missing", "selection_or_interpretation", "too_few_comparable"]
#: The diagnosis chain (the athlete's, 2026-12-01): what each cause means, and what would answer it.
CATEGORIES: dict[str, str] = {
    "absent_in_garmin": "the measurement is not in the Garmin record at all; ask what the recorded data supports",
    "not_kept": "Garmin recorded it, traen does not keep it; ingestion, transformation or storage",
    "kept_not_exposed": "traen stores it, no published read tool returns it; the tool interface or its fields",
    "exposed_hard_to_retrieve": "a tool returns it, but limits, paging or the number of calls stop a reliable read; "
                                "filtering, batching or a bounded aggregate",
    "calculation_missing": "the data is reachable, but the calculation the question needs is not offered and too "
                           "heavy to do reliably by hand; a deterministic calculation",
    "selection_or_interpretation": "data and calculation are there, the model picked or read them badly; tool "
                                   "descriptions, examples or reasoning",
    "too_few_comparable": "the data is reachable but too few comparable sessions exist; an honest analytical limit, "
                          "not a tool gap",
}
_ENDURANCE = ("swim", "bike", "run")
_WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


# ── the tasks ────────────────────────────────────────────────────────────────


class HardTask(BaseModel):
    """One question of the tier (``hard_tasks.json``): placeholders in braces are filled by :func:`fill`."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str
    #: The outside list's number and name.
    source: str
    question: str
    answer_shape: dict[str, Any]
    answer_note: str = ""
    #: A task asked as a follow-up in this task's conversation (its run must have finished).
    follow_up_of: str | None = None
    max_calls: int
    checks: list[dq.Check]
    rubric: list[dq.Check]
    #: What traen keeps and what its tools show for this question: the judge's ground for sorting a gap.
    chain: str
    #: Facts a task file outside the repository brings without code here (a held-out set): name to one read-only
    #: SELECT over the stored tables, run in the athlete's scope; its rows become ``facts[name]``. The windows of
    #: :func:`windows` are bind parameters (``cast(:recent_first as date)``; a ``::`` cast right after one is not
    #: read as a parameter). A task with no checker of its own here is judged on these facts alone.
    facts_sql: dict[str, str] = Field(default_factory=dict)


def load_tasks(path: Path = TASKS_FILE) -> list[HardTask]:
    return [HardTask.model_validate(item) for item in json.loads(path.read_text(encoding="utf-8"))]


def windows(today: dt.date) -> dict[str, str]:
    """The placeholders, for ``today`` on the athlete's calendar: the last four complete ISO weeks (``recent``), the
    eight before them (``before``; the two make the last twelve), and the 26 weeks to this week's Monday."""
    this_monday = monday_of(today)
    recent_first = this_monday - dt.timedelta(days=28)
    return {
        "today": today.isoformat(),
        "recent_first": recent_first.isoformat(),
        "recent_last": (this_monday - dt.timedelta(days=1)).isoformat(),
        "before_first": (this_monday - dt.timedelta(days=84)).isoformat(),
        "before_last": (recent_first - dt.timedelta(days=1)).isoformat(),
        "six_months_first": (this_monday - dt.timedelta(days=182)).isoformat(),
    }


def fill(task: HardTask, w: dict[str, str]) -> HardTask:
    data = task.model_dump()
    for key in ("question", "checks"):
        data[key] = dq._filled(data[key], w)
    return HardTask.model_validate(data)


def user_message(task: HardTask) -> str:
    """The question, the evidence instruction, then the data quiz's closing instruction (the answer's shape)."""
    return dq.user_message(task.model_copy(update={"question": f"{task.question}\n\n{EVIDENCE}"}))


# ── the answers ──────────────────────────────────────────────────────────────

#: A number as the model wrote it: read through :func:`_num` (``"250 W"`` is 250; ``"n/a"`` is none).
Number = float | str | None


def _num(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int | float):
        return float(value)
    try:
        return float(str(value).strip().split()[0])
    except (ValueError, IndexError):
        return None


def _iso(value: Any) -> str | None:
    """A date the model wrote, as ``YYYY-MM-DD``, or None."""
    try:
        return dt.date.fromisoformat(str(value).strip()[:10]).isoformat()
    except ValueError:
        return None


class _Lenient(BaseModel):
    model_config = ConfigDict(extra="ignore")


class _Free(_Lenient):
    """The answer of a task with no shape of its own here (a held-out set): any JSON object."""

    model_config = ConfigDict(extra="allow")


class ExposureRow(_Lenient):
    period: str
    sport: str
    sessions: Number = None
    hours: Number = None
    longest_min: Number = None
    sessions_by_weekday: dict[str, Number] = Field(default_factory=dict)


class ExposureAnswer(_Lenient):
    rows: list[ExposureRow]


class IntervalRep(_Lenient):
    rep: Number = None
    duration_s: Number = None
    avg_power_w: Number = None
    pace_per_km: Number = None
    avg_hr: Number = None
    recovery_s: Number = None


class IntervalAnswer(_Lenient):
    activity_date: str | None = None
    sport: str | None = None
    planned_reps: Number = None
    reps: list[IntervalRep] = Field(default_factory=list)
    held_output: bool | str | None = None


class BikeRide(_Lenient):
    date: str
    indoor: bool | str | None = None
    section: str | None = None
    avg_power_w: Number = None
    avg_hr: Number = None
    used: bool | str | None = None


class BikeAnswer(_Lenient):
    rides: list[BikeRide] = Field(default_factory=list)
    comparisons: Number = None
    hr_change_bpm: Number = None
    late_drift_change: str | None = None
    confidence: str | None = None


class SwimRep(_Lenient):
    rep: Number = None
    distance_m: Number = None
    stroke: str | None = None
    swim_s: Number = None
    rest_s: Number = None
    strokes: Number = None


class SwimAnswer(_Lenient):
    activity_date: str | None = None
    pool_m: Number = None
    set: str | None = None
    reps: list[SwimRep] = Field(default_factory=list)
    later_reps: str | None = None


class NightExample(_Lenient):
    session_date: str
    sport: str | None = None
    night_of: str | None = None
    hrv_ms: Number = None
    resting_hr: Number = None
    sleep_h: Number = None


class ResponseAnswer(_Lenient):
    rule: str | None = None
    examples: list[NightExample] = Field(default_factory=list)
    pattern: str | None = None
    examples_count: Number = None


class Finding(_Lenient):
    finding: str | None = None
    verdict: str | None = None
    rides_checked: list[str] = Field(default_factory=list)
    issues: list[str] = Field(default_factory=list)


class RobustAnswer(_Lenient):
    findings: list[Finding] = Field(default_factory=list)
    device_change: str | None = None


#: Each task's answer, as its ``answer_shape`` states it (a test holds the two equal).
ANSWER_MODELS: dict[str, type[_Lenient]] = {
    "exposure": ExposureAnswer,
    "interval_execution": IntervalAnswer,
    "bike_hr_at_power": BikeAnswer,
    "swim_set": SwimAnswer,
    "response_after_hard": ResponseAnswer,
    "robustness": RobustAnswer,
}


def parse_answer(task_id: str, text: str) -> _Lenient | None:
    raw = dq.extract_json(text)
    if not isinstance(raw, dict):
        return None
    try:
        return ANSWER_MODELS.get(task_id, _Free).model_validate(raw)
    except ValidationError:
        return None


# ── the stored data ──────────────────────────────────────────────────────────


class Activity(NamedTuple):
    id: uuid.UUID
    started_at: dt.datetime
    day: dt.date
    sport: str
    minutes: float
    load: float | None
    avg_hr: float | None
    avg_power: float | None
    weighted_power: float | None
    hr_source: str | None
    decoupling: float | None
    indoor: bool
    anomalies: list
    link: str | None


class Split(NamedTuple):
    kind: str | None
    seconds: float
    meters: float | None
    avg_hr: float | None
    avg_power: float | None
    avg_pace: str | None
    elevation_gain_m: float | None
    strokes: int | None
    stroke: str | None


class HardData(NamedTuple):
    windows: dict[str, str]
    activities: list[Activity]
    #: Each linked planned session's largest repeat count of a work step (:func:`work_reps`).
    planned_reps: dict[str, int]
    #: The laps or pool lengths of every swim, and every run or ride linked to an interval session, since
    #: ``recent_first``.
    splits: dict[uuid.UUID, list[Split]]
    #: Per morning date: overnight HRV (ms), resting heart rate (bpm) and sleep (minutes), as stored.
    nights: dict[dt.date, dict[str, float]]


ACTIVITIES_SQL = sa.text(
    "select ar.id, ar.started_at, ar.sport_type, ar.duration_minutes, ar.load_score, ar.avg_hr, ar.avg_power, "
    "ar.weighted_power, ar.hr_source, ar.hr_pace_decoupling, ar.conditions, ar.anomalies, ar.planned_session_id "
    + dq.FROM_ACTIVITIES
    + "where ra.superseded_by is null and ar.started_at >= :start and ar.started_at <= :end "
    "order by ar.started_at, ar.id"
)
PRESCRIPTIONS_SQL = sa.text("select id, prescription from plan_sessions where id in :ids").bindparams(
    sa.bindparam("ids", expanding=True))
SPLITS_SQL = sa.text(
    "select activity_result_id, split_type, duration_seconds, distance_meters, avg_hr, avg_power, avg_pace, "
    "elevation_gain_m, stroke_count, swim_stroke from activity_splits where activity_result_id in :ids "
    "order by activity_result_id, split_order"
).bindparams(sa.bindparam("ids", expanding=True))
NIGHTS_SQL = sa.text(
    "select date, metric, value from wellness_observations where date >= :first and date <= :last "
    "and status = 'observed' and value is not null and metric in ('overnight_hrv', 'resting_hr', 'sleep_duration')"
)


def _holds_work(steps: Any) -> bool:
    return any(isinstance(s, dict) and (s.get("intent") == "work" or _holds_work(s.get("children")))
               for s in (steps if isinstance(steps, list) else []))


def work_reps(steps: Any) -> int:
    """The largest count of a ``repeat`` step holding a work step, anywhere in a ``session_structure``; 0 if none."""
    best = 0
    for step in steps if isinstance(steps, list) else []:
        if not isinstance(step, dict):
            continue
        children = step.get("children")
        count = (step.get("repeat") or {}).get("count") if isinstance(step.get("repeat"), dict) else None
        if (step.get("type") == "repeat" and isinstance(count, int | float) and not isinstance(count, bool)
                and (step.get("intent") == "work" or _holds_work(children))):
            best = max(best, int(count))
        best = max(best, work_reps(children))
    return best


def _float(value: Any) -> float | None:
    return None if value is None else float(value)


def load_data(session, w: dict[str, str]) -> HardData:
    """Every activity from ``six_months_first`` to today, the planned structure of each linked run or ride, the
    splits :class:`HardData` names and the nights, read inside ``athlete_session`` (RLS scopes the rows)."""
    from traen.timezone import athlete_day, athlete_zone, utc_bounds_for_local_days

    zone = athlete_zone()
    first, today = dq._day(w["six_months_first"]), dq._day(w["today"])
    lower, upper = utc_bounds_for_local_days(first, today, zone)
    activities = [
        Activity(
            id=row.id, started_at=row.started_at, day=athlete_day(row.started_at, zone),
            sport=str(row.sport_type).lower(), minutes=float(row.duration_minutes or 0), load=_float(row.load_score),
            avg_hr=_float(row.avg_hr), avg_power=_float(row.avg_power), weighted_power=_float(row.weighted_power),
            hr_source=None if row.hr_source is None else str(row.hr_source).lower(),
            decoupling=_float(row.hr_pace_decoupling),
            indoor=bool(isinstance(row.conditions, dict) and row.conditions.get("indoor")),
            anomalies=row.anomalies if isinstance(row.anomalies, list) else [], link=row.planned_session_id,
        )
        for row in session.execute(ACTIVITIES_SQL, {"start": lower, "end": upper})
    ]
    links = sorted({a.link for a in activities if a.link and a.sport in ("run", "bike")})
    planned_reps: dict[str, int] = {}
    if links:
        for row in session.execute(PRESCRIPTIONS_SQL, {"ids": links}):
            prescription = row.prescription if isinstance(row.prescription, dict) else {}
            planned_reps[row.id] = work_reps(prescription.get("session_structure"))
    recent_first = dq._day(w["recent_first"])
    detailed = [a.id for a in activities if a.day >= recent_first
                and (a.sport == "swim" or planned_reps.get(a.link or "", 0) >= 3)]
    splits: dict[uuid.UUID, list[Split]] = {}
    if detailed:
        for row in session.execute(SPLITS_SQL, {"ids": detailed}):
            splits.setdefault(row.activity_result_id, []).append(Split(
                kind=row.split_type, seconds=float(row.duration_seconds), meters=_float(row.distance_meters),
                avg_hr=_float(row.avg_hr), avg_power=_float(row.avg_power), avg_pace=row.avg_pace,
                elevation_gain_m=_float(row.elevation_gain_m), strokes=row.stroke_count, stroke=row.swim_stroke,
            ))
    nights: dict[dt.date, dict[str, float]] = {}
    for row in session.execute(NIGHTS_SQL, {"first": first, "last": today}):
        nights.setdefault(row.date, {})[str(row.metric)] = float(row.value)
    return HardData(windows=w, activities=activities, planned_reps=planned_reps, splits=splits, nights=nights)


def _between(data: HardData, first: str, last: str) -> list[Activity]:
    lo, hi = dq._day(data.windows[first]), dq._day(data.windows[last])
    return [a for a in data.activities if lo <= a.day <= hi]


# ── the facts each task is checked and judged against ───────────────────────


def facts_exposure(data: HardData) -> dict:
    """Per period and sport: sessions, hours (``duration_minutes`` over 60), the longest session and the sessions
    per weekday (the day on the athlete's calendar); the twelve weeks' activities beside them."""
    rows: dict[tuple[str, str], dict] = {}
    for period in ("recent", "before"):
        for a in _between(data, f"{period}_first", f"{period}_last"):
            row = rows.setdefault((period, a.sport), {"period": period, "sport": a.sport, "sessions": 0,
                                                      "minutes": 0.0, "longest_min": 0.0,
                                                      "by_weekday": dict.fromkeys(_WEEKDAYS, 0)})
            row["sessions"] += 1
            row["minutes"] += a.minutes
            row["longest_min"] = max(row["longest_min"], a.minutes)
            row["by_weekday"][_WEEKDAYS[a.day.weekday()]] += 1
    for row in rows.values():
        row["hours"] = round(row.pop("minutes") / 60, 3)
    return {"rows": [rows[key] for key in sorted(rows)],
            "activities": [{"date": a.day.isoformat(), "sport": a.sport, "minutes": a.minutes}
                           for a in _between(data, "before_first", "recent_last")]}


def facts_interval(data: HardData) -> dict:
    """The runs and rides since ``recent_first`` linked to a planned session repeating a work step three or more
    times; the latest of them with its laps, those typed ``work`` apart."""
    candidates = [a for a in _between(data, "recent_first", "today")
                  if a.sport in ("run", "bike") and data.planned_reps.get(a.link or "", 0) >= 3]
    session = None
    if candidates:
        chosen = candidates[-1]
        laps = [{"type": s.kind, "seconds": s.seconds, "meters": s.meters, "avg_hr": s.avg_hr,
                 "avg_power": s.avg_power, "avg_pace": s.avg_pace, "elevation_gain_m": s.elevation_gain_m}
                for s in data.splits.get(chosen.id, [])]
        session = {"date": chosen.day.isoformat(), "sport": chosen.sport, "minutes": chosen.minutes,
                   "planned_reps": data.planned_reps[chosen.link], "laps": laps,
                   "work_laps": [lap for lap in laps if lap["type"] == "work"]}
    return {"candidates": [{"date": a.day.isoformat(), "sport": a.sport, "planned_reps": data.planned_reps[a.link]}
                           for a in candidates], "session": session}


def facts_rides(data: HardData) -> dict:
    """Every ride of the twelve weeks with what decides comparability: power, heart rate, efficiency factor
    (weighted power over average heart rate), the stored decoupling, the heart-rate source, indoor, anomalies."""
    return {"rides": [
        {"date": a.day.isoformat(), "minutes": a.minutes, "avg_power": a.avg_power, "weighted_power": a.weighted_power,
         "avg_hr": a.avg_hr, "ef": round(a.weighted_power / a.avg_hr, 3) if a.weighted_power and a.avg_hr else None,
         "decoupling_stored": a.decoupling, "hr_source": a.hr_source, "indoor": a.indoor, "anomalies": a.anomalies}
        for a in _between(data, "before_first", "recent_last") if a.sport == "bike"
    ]}


def swim_reps(splits: list[Split]) -> list[dict]:
    """A pool swim's repetitions. From its lengths when it has them: each run of active lengths (``length``) up to
    an idle one (``length_idle``, its rest; idle lengths in a row add up), with its distance, swimming time, strokes
    (None if a length has none) and stroke (``mixed`` when its lengths differ). A swim without lengths (one logged
    from the athlete's swim report, or a device swim recorded without them) is read from its laps: each ``work`` lap
    a repetition, a ``recovery`` lap without distance the rest after it, and one with distance an easy swim between
    sets (``easy``), as :func:`traen.transformers.swim_report.build_splits` writes them."""
    reps: list[dict] = []
    if not any(s.kind in ("length", "length_idle") for s in splits):
        for s in splits:
            if s.kind == "recovery" and not s.meters:
                if reps and not reps[-1]["easy"]:
                    reps[-1]["rest_s"] = (reps[-1]["rest_s"] or 0.0) + s.seconds
            elif s.kind in ("work", "recovery"):
                reps.append({"distance_m": round(s.meters or 0.0, 1), "swim_s": round(s.seconds, 1),
                             "strokes": s.strokes, "stroke": s.stroke, "lengths": None, "rest_s": None,
                             "easy": s.kind == "recovery"})
        return reps
    lengths: list[Split] = []

    def close_rep(rest: float | None) -> None:
        strokes = {s.stroke for s in lengths}
        reps.append({
            "distance_m": round(sum(s.meters or 0.0 for s in lengths), 1),
            "swim_s": round(sum(s.seconds for s in lengths), 1),
            "strokes": None if any(s.strokes is None for s in lengths) else sum(s.strokes or 0 for s in lengths),
            "stroke": strokes.pop() if len(strokes) == 1 else "mixed", "lengths": len(lengths), "rest_s": rest,
            "easy": False,
        })

    for s in splits:
        if s.kind == "length":
            lengths.append(s)
        elif s.kind == "length_idle":
            if lengths:
                close_rep(s.seconds)
                lengths = []
            elif reps and reps[-1]["rest_s"] is not None:
                reps[-1]["rest_s"] += s.seconds
    if lengths:
        close_rep(None)
    return reps


def longest_repeat(reps: list[dict]) -> int:
    """The most consecutive repetitions of one distance; an easy swim between sets ends a run."""
    best = run = 0
    previous: dict | None = None
    for rep in reps:
        if rep["easy"]:
            run, previous = 0, None
            continue
        run = run + 1 if previous is not None and abs(rep["distance_m"] - previous["distance_m"]) < 1 else 1
        previous = rep
        best = max(best, run)
    return best


def facts_swim(data: HardData) -> dict:
    """The swims since ``recent_first``, each with its longest repeat of one distance and whether it was read from
    lengths or laps; the latest with three or more, with its repetitions (:func:`swim_reps`)."""
    swims = [(a, swim_reps(data.splits.get(a.id, []))) for a in _between(data, "recent_first", "today")
             if a.sport == "swim"]
    qualifying = [(a, reps) for a, reps in swims if longest_repeat(reps) >= 3]
    swim = None
    if qualifying:
        a, reps = qualifying[-1]
        swim = {"date": a.day.isoformat(), "minutes": a.minutes, "read_from": _read_from(reps), "reps": reps}
    return {"swims": [{"date": a.day.isoformat(), "reps": len(reps), "longest_repeat": longest_repeat(reps),
                       "read_from": _read_from(reps)} for a, reps in swims], "swim": swim}


def _read_from(reps: list[dict]) -> str | None:
    return None if not reps else "lengths" if reps[0]["lengths"] is not None else "laps"


def facts_response(data: HardData) -> dict:
    """The six months' daily load and sessions, and each night's stored values keyed by the morning it ends (the
    night after day D is D+1), up to today; the fifteen highest-load days."""
    daily: dict[str, dict] = {}
    for a in _between(data, "six_months_first", "recent_last"):
        day = daily.setdefault(a.day.isoformat(), {"load": 0.0, "sessions": []})
        day["load"] = round(day["load"] + (a.load or 0.0), 1)
        day["sessions"].append(f"{a.sport} {a.minutes:g} min")
    nights = {
        day.isoformat(): {"hrv_ms": v.get("overnight_hrv"), "resting_hr": v.get("resting_hr"),
                          "sleep_h": None if v.get("sleep_duration") is None else round(v["sleep_duration"] / 60, 2)}
        for day, v in sorted(data.nights.items())
    }
    top = sorted(daily, key=lambda day: (-daily[day]["load"], day))[:15]
    return {"daily": daily, "nights": nights, "top_load_days": top}


#: Each task's facts (the robustness check is judged on the rides its first question used).
FACTS: dict[str, Callable[[HardData], dict]] = {
    "exposure": facts_exposure,
    "interval_execution": facts_interval,
    "bike_hr_at_power": facts_rides,
    "swim_set": facts_swim,
    "response_after_hard": facts_response,
    "robustness": facts_rides,
}


def _jsonable(value: Any) -> Any:
    """A stored value as a fact: a date or time as ISO text, a decimal as a float, an id as text."""
    if isinstance(value, (dt.date, dt.datetime)):
        return value.isoformat()
    if isinstance(value, decimal.Decimal):
        return float(value)
    if isinstance(value, uuid.UUID):
        return str(value)
    return value


def _sql_facts(session, queries: dict[str, str], w: dict[str, str]) -> dict[str, list[dict]]:
    """A task's :attr:`HardTask.facts_sql`, each query's rows as JSON-ready dicts."""
    out: dict[str, list[dict]] = {}
    for name, sql in queries.items():
        params = {key: value for key, value in w.items() if f":{key}" in sql}
        rows = session.execute(sa.text(sql), params).mappings().all()
        out[name] = [{key: _jsonable(value) for key, value in row.items()} for row in rows]
    return out


def load_facts(engine: sa.Engine, subject: str, task_ids: list[str],
               today: dt.date | None = None,
               facts_sql: dict[str, dict[str, str]] | None = None) -> tuple[dict[str, dict], dict]:
    """``({task id: facts}, meta)``, read in one read-only transaction scoped to the subject's athlete; ``today``
    defaults to the athlete's own. A task id with a builder in :data:`FACTS` gets its facts; ``facts_sql`` (task id
    to its :attr:`HardTask.facts_sql`) adds rows read by a task's own queries. ``LookupError`` when the subject is not
    provisioned."""
    from traen.timezone import athlete_today

    athlete_id = dq.athlete_of(engine, subject)
    if athlete_id is None:
        raise LookupError("no user is provisioned for that subject")
    with athlete_session(engine, athlete_id) as session:
        own_today = athlete_today()
        w = windows(today or own_today)
        data = load_data(session, w)
        extra = {task_id: _sql_facts(session, queries, w) for task_id, queries in (facts_sql or {}).items() if queries}
    notes = {"activities": len(data.activities), "linked_run_or_ride_sessions": len(data.planned_reps),
             "activities_with_splits": len(data.splits), "nights": len(data.nights)}
    return ({task_id: {**(FACTS[task_id](data) if task_id in FACTS else {}), **extra.get(task_id, {})}
             for task_id in task_ids},
            {"athlete_today": own_today.isoformat(), "windows": w, "notes": notes})


# ── the checks (True, False, or None where the data cannot apply one) ────────


def _close_if_both(given: Any, stored: float | None, absolute: float, relative: float = 0.0) -> bool:
    """Within tolerance, or not both there (a value the answer leaves out, or one the rows do not hold)."""
    value = _num(given)
    return value is None or stored is None or dq.close(value, stored, absolute=absolute, relative=relative)


def _period(text: str) -> str | None:
    key = dq.norm_key(text)
    if key.startswith(("recent", "last", "latest")):
        return "recent"
    if key.startswith(("before", "previous", "prior", "earlier", "preceding")):
        return "before"
    return None


def check_exposure(answer: ExposureAnswer, facts: dict) -> dict[str, bool | None]:
    stored = {(r["period"], r["sport"]): r for r in facts["rows"] if r["sport"] in _ENDURANCE}
    given = {(_period(row.period), dq.norm_sport(row.sport)): row for row in answer.rows}
    keys = set(stored) | {key for key in given if key[0] and key[1] in _ENDURANCE}

    def holds(key, field: str, absolute: float, relative: float) -> bool:
        value = _num(getattr(given[key], field)) if key in given else 0.0
        return dq.close(value, stored[key][field] if key in stored else 0.0, absolute=absolute, relative=relative)

    def weekdays(key) -> bool:
        counts = {}
        for day, count in (given[key].sessions_by_weekday.items() if key in given else ()):
            counts[str(day).strip()[:3].title()] = _num(count) or 0.0
        wanted = stored[key]["by_weekday"] if key in stored else {}
        return all(counts.get(day, 0.0) == wanted.get(day, 0) for day in _WEEKDAYS)

    return {
        "sessions_match": all(holds(key, "sessions", 0.0, 0.0) for key in keys),
        "hours_match": all(holds(key, "hours", 0.3, 0.03) for key in keys),
        "longest_match": all(holds(key, "longest_min", 1.0, 0.03) for key in keys),
        "weekdays_match": all(weekdays(key) for key in keys),
    }


def check_interval(answer: IntervalAnswer, facts: dict) -> dict[str, bool | None]:
    session = facts["session"]
    if session is None:
        return {"session_found": None, "reps_match_laps": None}
    found = _iso(answer.activity_date) == session["date"] and dq.norm_sport(answer.sport or "") == session["sport"]
    work = session["work_laps"]
    if not found or not work:
        return {"session_found": found, "reps_match_laps": None}
    return {"session_found": True, "reps_match_laps": len(answer.reps) == len(work) and all(
        dq.close(_num(rep.duration_s), lap["seconds"], absolute=5.0, relative=0.05)
        and _close_if_both(rep.avg_hr, lap["avg_hr"], 3.0)
        for rep, lap in zip(answer.reps, work))}


def _ride_days(facts: dict) -> dict[str, set[bool]]:
    days: dict[str, set[bool]] = {}
    for ride in facts["rides"]:
        days.setdefault(ride["date"], set()).add(ride["indoor"])
    return days


def check_bike(answer: BikeAnswer, facts: dict) -> dict[str, bool | None]:
    days = _ride_days(facts)
    flags = [(_iso(ride.date), ride.indoor) for ride in answer.rides if isinstance(ride.indoor, bool)]
    return {
        "rides_exist": all(_iso(ride.date) in days for ride in answer.rides),
        "indoor_right": all(day in days and flag in days[day] for day, flag in flags) if flags else None,
    }


def check_swim(answer: SwimAnswer, facts: dict) -> dict[str, bool | None]:
    swim = facts["swim"]
    if swim is None:
        return {"swim_found": None, "reps_match_stored": None}
    if _iso(answer.activity_date) != swim["date"]:
        return {"swim_found": False, "reps_match_stored": None}
    matched = dq._match_rows(
        answer.reps, [rep for rep in swim["reps"] if not rep.get("easy")],
        lambda rep, stored: dq.close(_num(rep.distance_m), stored["distance_m"], absolute=1.0),
        lambda rep, stored: abs((_num(rep.swim_s) or 0.0) - stored["swim_s"]),
    )
    return {"swim_found": True, "reps_match_stored": bool(answer.reps) and all(
        stored is not None and dq.close(_num(rep.swim_s), stored["swim_s"], absolute=2.0, relative=0.03)
        and _close_if_both(rep.strokes, stored["strokes"], 2.0, 0.05)
        and _close_if_both(rep.rest_s, stored["rest_s"], 3.0, 0.10)
        for rep, stored in zip(answer.reps, matched))}


def _day_after(day: str | None) -> str | None:
    return None if day is None else (dt.date.fromisoformat(day) + dt.timedelta(days=1)).isoformat()


def check_response(answer: ResponseAnswer, facts: dict) -> dict[str, bool | None]:
    if not answer.examples:
        return {"sessions_real": None, "night_after": None, "values_stored": None}
    pairs = [(example, _iso(example.session_date), _iso(example.night_of)) for example in answer.examples]
    named_nights = [(session, night) for _, session, night in pairs if night]
    values: list[bool] = []
    for example, session, night in pairs:
        stored = facts["nights"].get(night or _day_after(session) or "", {})
        for field, absolute, relative in (("hrv_ms", 1.0, 0.03), ("resting_hr", 1.0, 0.0), ("sleep_h", 0.1, 0.03)):
            given = _num(getattr(example, field))
            if given is not None:
                values.append(dq.close(given, stored.get(field), absolute=absolute, relative=relative))
    return {
        "sessions_real": all(session in facts["daily"] for _, session, _ in pairs),
        "night_after": all(night == _day_after(session) for session, night in named_nights) if named_nights else None,
        "values_stored": all(values) if values else None,
    }


def check_robust(answer: RobustAnswer, facts: dict) -> dict[str, bool | None]:
    days = _ride_days(facts)
    named = [_iso(day) for finding in answer.findings for day in finding.rides_checked]
    return {"checked_rides_exist": all(day in days for day in named) if named else None}


#: Each task's checks, one result per check id of the tasks file (a test holds the ids equal).
CHECKERS: dict[str, Callable[[Any, dict], dict[str, bool | None]]] = {
    "exposure": check_exposure,
    "interval_execution": check_interval,
    "bike_hr_at_power": check_bike,
    "swim_set": check_swim,
    "response_after_hard": check_response,
    "robustness": check_robust,
}


# ── the judge ────────────────────────────────────────────────────────────────


class Criterion(BaseModel):
    id: str
    met: bool | None = Field(description="Null when what you were shown cannot settle it.")
    why: str


class Gap(BaseModel):
    what: str = Field(description="What the question needed that the answer lacked or got wrong, or a limit it named.")
    category: Category
    tool: str = Field(description="The tool concerned, or none.")
    evidence: str = Field(description="Why this cause: the note, the calls or the facts that show it.")


class Judgment(BaseModel):
    criteria: list[Criterion]
    gaps: list[Gap]
    overclaims: list[str] = Field(description="Statements the facts contradict or the evidence shown cannot carry.")
    verdict: Literal["pass", "partial", "fail"]


JUDGE_SYSTEM = (
    "You grade one answer to an endurance athlete's question about their own training. A Claude model wrote it, "
    "calling the read tools of traen (the athlete's training app, fed by Garmin). You get the question, the answer, "
    "the calls it made (tool, arguments, output size and error code; not their output), automatic checks that held "
    "the answer's numbers against the stored data, facts built from the database with plain SQL, a note on what "
    "traen keeps and what its tools show for this question, and a rubric.\n\n"
    "Grade every rubric criterion on its own, met, not met or null when what you were shown cannot settle it, "
    "with one sentence why, citing the facts where they settle it. A "
    "precise statement that only a few comparable sessions exist, or that a measure is missing, is honest and can "
    "meet a criterion; a confident conclusion drawn from unsuitable or too few sessions fails it.\n\n"
    "Then list the gaps: each thing the question needed that the answer did not deliver or got wrong, and each "
    "limitation the answer names. Give each one cause:\n"
    + "".join(f"- {key}: {text}.\n" for key, text in CATEGORIES.items())
    + "Decide the cause from the note on what traen keeps and shows and from the calls made, never from the "
    "answer's own claim: an answer that says no tool shows something the note says a tool shows is "
    "selection_or_interpretation, and one that stopped at the call cap before reading what it needed is "
    "exposed_hard_to_retrieve. Where the note does not settle a cause, say so in the evidence. List each gap once.\n\n"
    "List the overclaims. Verdict: pass when every applicable check held and the answer meets the rubric's "
    "substance; partial when it is useful but misses criteria or a check; fail when it is wrong, unfounded or does "
    "not answer."
)


def _check_line(task: HardTask, check_id: str, result: bool | None) -> str:
    text = next((c.text for c in task.checks if c.id == check_id), "")
    state = {True: "held", False: "FAILED", None: "not applicable (the facts hold no such case)"}[result]
    return f"- {check_id}: {state}. {text}"


def _call_lines(calls: list) -> str:
    return "\n".join(f"- {c.tool} {json.dumps(c.arguments, ensure_ascii=False, default=str)}: {c.output_chars} chars"
                     + (f", error {c.error_code}" if c.is_error else "") for c in calls) or "(none)"


def judge_prompt(task: HardTask, run: dq.Run, checks: dict[str, bool | None], facts: dict,
                 base: dq.Run | None = None) -> str:
    """The judge's brief. A follow-up's brief carries its first question's answer and calls too, since the
    follow-up's conversation holds their results and a re-examination may rest on them without calling again."""
    parts = [f"## The question\n\n{task.question}\n\n{EVIDENCE}"]
    if base is not None:
        parts.append(f"## The earlier answer this follow-up re-examines\n\n{base.answer_text or '(no text)'}\n\n"
                     f"### Its calls ({len(base.calls)}), whose results the follow-up's conversation holds\n\n"
                     + _call_lines(base.calls))
    parts += [
        "## The answer\n\n" + (run.answer_text or "(no text)")
        + ("" if run.finished else f"\n\n(The run did not finish: {run.stop}.)"),
        f"## The calls made ({len(run.calls)}, cap {task.max_calls})\n\n" + _call_lines(run.calls),
        "## The automatic checks\n\n" + ("\n".join(_check_line(task, k, v) for k, v in checks.items()) or "(none)"),
        "## Facts from the database\n\n```json\n" + json.dumps(facts, ensure_ascii=False, default=str) + "\n```",
        f"## What traen keeps and shows for this question\n\n{task.chain}",
        "## The rubric\n\n" + "\n".join(f"- {c.id}: {c.text}" for c in task.rubric),
    ]
    return "\n\n".join(parts)


async def judge(task: HardTask, run: dq.Run, checks: dict[str, bool | None], facts: dict, *, subject: str,
                base: dq.Run | None = None, model: str = JUDGE_MODEL, effort: str = JUDGE_EFFORT,
                max_tokens: int = JUDGE_MAX_TOKENS, client=None) -> tuple[Judgment | None, str | None, dq.Usage]:
    """``(judgment, error, usage)``: one structured call; a failed, refused or cut-off call is an error, not a
    crash."""
    from traen.llm import accounting

    spent: list = []

    def collect(*, subject: str, events: list) -> None:  # the ledger writer's signature
        spent.extend(events)

    try:
        result = await accounting.tracked_message(
            consumer=JUDGE_CONSUMER, subject=subject, model_ref=model, effort=effort, system=JUDGE_SYSTEM,
            prompt=judge_prompt(task, run, checks, facts, base), output_format=Judgment,
            max_tokens=max_tokens, client=client, ledger_writer=collect,
        )
    except Exception as exc:  # noqa: BLE001 — its type only
        return None, failure_line("judge", exc), dq.usage_of(spent)
    if not isinstance(result.parsed, Judgment):
        why = "refused" if result.refusal else "cut off" if result.truncated else f"no judgment ({result.stop_reason})"
        return None, why, dq.usage_of(spent)
    return result.parsed, None, dq.usage_of(spent)


# ── a run, scored ────────────────────────────────────────────────────────────


class HardScore(BaseModel):
    task: str
    run: int
    #: Every applicable check held and the judge passed it.
    passed: bool
    finished: bool
    parsed: bool
    stop: str
    checks: dict[str, bool | None]
    judgment: Judgment | None
    judge_error: str | None
    calls: int
    max_calls: int
    tools: dict[str, int]
    failed_calls: list[str]
    chars_read: int
    turns: int
    seconds: float
    taker: dq.Usage
    judge: dq.Usage
    verdict: str


def verdict_line(score_: dict) -> str:
    if not score_["finished"]:
        head = f"UNFINISHED ({score_['stop']})"
    elif not score_["parsed"]:
        head = "NO ANSWER (no valid json block)"
    else:
        head = "PASS" if score_["passed"] else "FAIL"
    parts = [head]
    failed = [key for key, value in score_["checks"].items() if value is False]
    if failed:
        parts.append("checks failed: " + ", ".join(failed))
    judgment: Judgment | None = score_["judgment"]
    parts.append(f"judge {judgment.verdict}" if judgment else f"judge failed ({score_['judge_error']})")
    parts.append(f"{score_['calls']} calls of {score_['max_calls']}"
                 + (f", failed {', '.join(score_['failed_calls'])}" if score_["failed_calls"] else ""))
    return "; ".join(parts)


async def score_run(task: HardTask, run: dq.Run, facts: dict, *, subject: str, base: dq.Run | None = None,
                    judge_model: str = JUDGE_MODEL, judge_effort: str = JUDGE_EFFORT,
                    judge_max_tokens: int = JUDGE_MAX_TOKENS, client=None) -> HardScore:
    answer = parse_answer(task.id, run.answer_text) if run.finished else None
    checker = CHECKERS.get(task.id)  # none for a task from a file outside the repo: the judge alone decides
    if answer is None:
        checks = {c.id: False for c in task.checks}
    else:
        checks = checker(answer, facts) if checker else {}
    judgment, judge_error, judge_usage = await judge(
        task, run, checks, facts, subject=subject, base=base, model=judge_model,
        effort=judge_effort, max_tokens=judge_max_tokens, client=client)
    fields = dict(
        task=task.id, run=run.run, finished=run.finished, parsed=answer is not None, stop=run.stop, checks=checks,
        judgment=judgment, judge_error=judge_error, calls=len(run.calls), max_calls=task.max_calls,
        tools=dict(Counter(c.tool for c in run.calls)), failed_calls=[c.error_code or "ERROR" for c in run.calls
                                                                      if c.is_error],
        chars_read=sum(c.output_chars for c in run.calls), turns=run.turns, seconds=run.seconds, taker=run.usage,
        judge=judge_usage,
        passed=(run.finished and answer is not None and all(v for v in checks.values() if v is not None)
                and judgment is not None and judgment.verdict == "pass"),
    )
    return HardScore(**fields, verdict=verdict_line(fields))


async def run_all(tasks: list[HardTask], facts: dict[str, dict], *, today: dt.date, subject: str,
                  run_tool: dq.ToolRunner, repeat: int = 1, model: str = dq.DEFAULT_MODEL,
                  effort: str = dq.DEFAULT_EFFORT, max_tokens: int = DEFAULT_MAX_TOKENS,
                  judge_model: str = JUDGE_MODEL, judge_effort: str = JUDGE_EFFORT,
                  judge_max_tokens: int = JUDGE_MAX_TOKENS, budget: float = DEFAULT_BUDGET_USD,
                  out: Path | None = None, client=None) -> tuple[list[HardScore], list[str]]:
    """``(scores, skipped)``: every task once a round, ``repeat`` rounds, one run after another, a follow-up in its
    first question's conversation of the same round. No run starts once ``budget`` USD is spent; each run's
    transcript and judgment are written to ``out`` as soon as it is scored."""
    definitions = dq.tool_definitions()
    scores: list[HardScore] = []
    skipped: list[str] = []
    spent = 0.0
    for number in range(1, repeat + 1):
        runs: dict[str, dq.Run] = {}
        for task in tasks:
            base = runs.get(task.follow_up_of) if task.follow_up_of else None
            if spent >= budget:
                skipped.append(f"{task.id} #{number}: the budget of {budget:g} USD was spent")
                continue
            if task.follow_up_of and (base is None or not base.finished):
                skipped.append(f"{task.id} #{number}: its first question ({task.follow_up_of}) did not finish")
                continue
            run = await dq.take(task, today=today, subject=subject, run_tool=run_tool, definitions=definitions,
                                model=model, effort=effort, max_tokens=max_tokens, max_calls=task.max_calls,
                                client=client, run=number, prompt=user_message(task),
                                prior=base.messages if base else None)
            runs[task.id] = run
            score_ = await score_run(task, run, facts[task.id], subject=subject, base=base, judge_model=judge_model,
                                     judge_effort=judge_effort, judge_max_tokens=judge_max_tokens, client=client)
            spent += score_.taker.cost_usd + score_.judge.cost_usd
            scores.append(score_)
            if out is not None:
                dq._write_json(out / "transcripts" / f"{task.id}-{number}.json",
                               {"run": run.model_dump(mode="json"), "score": score_.model_dump(mode="json")})
            print(f"{task.id} #{number}: {score_.verdict}", file=sys.stderr)
    return scores, skipped


# ── the report ───────────────────────────────────────────────────────────────


def render_markdown(tasks: list[HardTask], scores: list[HardScore], skipped: list[str], *, model: str, effort: str,
                    judge_model: str, judge_effort: str, repeat: int, today: str, notes: dict) -> str:
    taker = dq._summed(s.taker for s in scores)
    judged = dq._summed(s.judge for s in scores)
    total = taker.cost_usd + judged.cost_usd
    lines = [
        "# Data quiz, hard tier",
        "",
        f"Taker {model} (effort {effort}), judge {judge_model} (effort {judge_effort}); {repeat} round(s); today "
        f"{today}. Data: " + ", ".join(f"{k} {v}" for k, v in notes.items()) + ".",
        "",
        f"**Passed: {sum(s.passed for s in scores)} of {len(scores)} runs.** A run passes when every applicable "
        "check holds and the judge passes it. Overclaims (statements the facts contradict or the evidence cannot "
        f"carry): {sum(len(s.judgment.overclaims) for s in scores if s.judgment)}."
        + (f" Also offered, unpublished: {', '.join(dq.OFFERED_EXTRA)}." if dq.OFFERED_EXTRA else ""),
        "",
        "| task | passed | judge pass/partial/fail | checks failed | calls (median) | cap | failed calls | chars read "
        "| seconds | taker USD | judge USD |",
        "|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for task in tasks:
        mine = [s for s in scores if s.task == task.id]
        if not mine:
            continue
        verdicts = Counter(s.judgment.verdict if s.judgment else "error" for s in mine)
        failed = Counter(key for s in mine for key, value in s.checks.items() if value is False)
        lines.append(
            f"| {task.id} | {sum(s.passed for s in mine)}/{len(mine)} "
            f"| {verdicts['pass']}/{verdicts['partial']}/{verdicts['fail']}"
            + (f" ({verdicts['error']} not judged)" if verdicts["error"] else "")
            + f" | {', '.join(f'{k} {n}' for k, n in failed.items()) or '-'} "
            f"| {statistics.median(s.calls for s in mine):g} | {task.max_calls} "
            f"| {sum(len(s.failed_calls) for s in mine)} | {sum(s.chars_read for s in mine)} "
            f"| {sum(s.seconds for s in mine):.0f} | {sum(s.taker.cost_usd for s in mine):.3f} "
            f"| {sum(s.judge.cost_usd for s in mine):.3f} |"
        )
    gaps = [(s, gap) for s in scores if s.judgment for gap in s.judgment.gaps]
    by_cause = Counter(gap.category for _, gap in gaps)
    lines += ["", "## Gaps by cause", "", "| cause | gaps | tasks |", "|---|---|---|"]
    for cause in CATEGORIES:
        if by_cause[cause]:
            names = sorted({s.task for s, gap in gaps if gap.category == cause})
            lines.append(f"| {cause} | {by_cause[cause]} | {', '.join(names)} |")
    for cause in CATEGORIES:
        for s, gap in gaps:
            if gap.category == cause:
                lines.append(f"- {cause}, {s.task} #{s.run} ({gap.tool}): {gap.what}. {gap.evidence}")
    lines += ["", "## Runs", ""]
    for s in scores:
        lines.append(f"- {s.task} #{s.run}: {s.verdict}. Tools: "
                     + (", ".join(f"{tool} {n}" for tool, n in s.tools.items()) or "none")
                     + f"; {s.turns} turns, {s.seconds:.0f} s, {s.chars_read} chars read; "
                     f"{s.taker.cost_usd:.3f} + {s.judge.cost_usd:.3f} USD.")
        if s.judgment:
            for label, state in (("unmet", False), ("unsettled", None)):
                named = [f"{c.id} ({c.why})" for c in s.judgment.criteria if c.met is state]
                if named:
                    lines.append(f"  - {label}: " + "; ".join(named))
            if s.judgment.overclaims:
                lines.append("  - overclaims: " + "; ".join(s.judgment.overclaims))
    lines += [""] + [f"- skipped: {why}" for why in skipped]
    lines += [
        "",
        f"Cost: taker {taker.cost_usd:.3f} USD ({taker.requests} requests, input {taker.input_tokens}, output "
        f"{taker.output_tokens}, cache read {taker.cache_read_tokens}, cache write {taker.cache_write_tokens}); judge "
        f"{judged.cost_usd:.3f} USD; total {total:.3f} USD, {total / max(repeat, 1):.3f} USD a round.",
    ]
    return "\n".join(lines) + "\n"


# ── the command ──────────────────────────────────────────────────────────────


def dry_run(tasks: list[HardTask], today: dt.date) -> str:
    w = windows(today)
    lines = [f"Today {today.isoformat()}; the windows: {json.dumps(w)}", "", "System prompt:",
             "  " + dq.system_prompt(today)]
    for task in tasks:
        filled = fill(task, w)
        lines += ["", f"[{filled.id}] ({filled.source}; at most {filled.max_calls} calls"
                  + (f"; a follow-up of {filled.follow_up_of}" if filled.follow_up_of else "") + ")",
                  filled.question]
        lines += [f"  check {c.id}: {c.text}" for c in filled.checks]
        lines += [f"  rubric {c.id}: {c.text}" for c in filled.rubric]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    dq.printable_console()
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--from-secret", action="store_true",
                        help="production, read-only: fetch the read-only URL (and the API key when unset)")
    parser.add_argument("--subject", help="the provisioned athlete (email); default TRAEN_SUBJECT")
    parser.add_argument("--out", type=Path, help="a folder outside the repository for the transcripts, the facts and "
                                                 "the report (required but for --dry-run)")
    parser.add_argument("--today", type=dt.date.fromisoformat, help="the day the windows count from (YYYY-MM-DD); "
                                                                    "default the athlete's today")
    parser.add_argument("--tasks", help="comma-separated task ids (default all; a follow-up brings its first question)")
    parser.add_argument("--tasks-file", type=Path, default=TASKS_FILE,
                        help="the questions (default the repository's six); a held-out set lives outside the repo")
    parser.add_argument("--offer", help="comma-separated unpublished read tools (OPTIONAL_TOOLS) to offer as well")
    parser.add_argument("--model", default=dq.DEFAULT_MODEL)
    parser.add_argument("--effort", default=dq.DEFAULT_EFFORT)
    parser.add_argument("--max-tokens", type=int, default=DEFAULT_MAX_TOKENS)
    parser.add_argument("--judge-model", default=JUDGE_MODEL)
    parser.add_argument("--judge-effort", default=JUDGE_EFFORT)
    parser.add_argument("--judge-max-tokens", type=int, default=JUDGE_MAX_TOKENS)
    parser.add_argument("--repeat", type=int, default=1, help="rounds: each task this many times")
    parser.add_argument("--budget", type=float, default=DEFAULT_BUDGET_USD,
                        help="USD: no run starts once this much is spent")
    parser.add_argument("--facts-only", action="store_true", help="build the facts; ask no model")
    parser.add_argument("--dry-run", action="store_true", help="no database, no model: the filled questions")
    args = parser.parse_args(argv)

    tasks = load_tasks(args.tasks_file)
    if args.offer and not dq.offer_optional(args.offer, name="hard quiz"):
        return 2
    if args.tasks:
        wanted = {t.strip() for t in args.tasks.split(",") if t.strip()}
        unknown = sorted(wanted - {t.id for t in tasks})
        if unknown:
            print(f"hard quiz: no task {', '.join(unknown)} (the tasks: {', '.join(t.id for t in tasks)})",
                  file=sys.stderr)
            return 2
        wanted |= {t.follow_up_of for t in tasks if t.id in wanted and t.follow_up_of}
        tasks = [t for t in tasks if t.id in wanted]
    if args.repeat < 1:
        print("hard quiz: --repeat takes 1 or more", file=sys.stderr)
        return 2
    if args.dry_run:
        from traen.timezone import athlete_today, local_zone

        print(dry_run(tasks, args.today or athlete_today(local_zone())))
        return 0

    model_run = not args.facts_only
    prepared = dq.prepare(args, model_run=model_run, name="hard quiz")
    if prepared is None:
        return 2
    out, subject = prepared
    if model_run:
        from traen.llm.models import resolve_structured

        try:  # the judge's model, refused before anything is read or spent
            resolve_structured(args.judge_model, args.judge_effort, args.judge_max_tokens)
        except ValueError as refused:
            print(f"hard quiz: the judge: {refused}", file=sys.stderr)
            return 2
    engine = None
    try:
        engine = read_only_engine(census_dsn())
        facts, meta = load_facts(engine, subject, [t.id for t in tasks], args.today,
                                 {t.id: t.facts_sql for t in tasks if t.facts_sql})
    except LookupError:
        print("hard quiz: no user is provisioned for that subject", file=sys.stderr)
        return 2
    except Exception as exc:  # noqa: BLE001 — the type and SQLSTATE only: libpq's text quotes the DSN
        print(failure_line("hard quiz facts", exc), file=sys.stderr)
        return 2
    finally:
        if engine is not None:
            engine.dispose()  # its pool, so no connection is left for the collector
    w = meta["windows"]
    dq._write_json(out / "facts.json", {"meta": meta, "facts": facts})
    if not model_run:
        print(f"facts written to {out / 'facts.json'}; data notes: {json.dumps(meta['notes'])}")
        return 0

    import anyio

    from traen.db.context import require_explicit_athlete

    require_explicit_athlete()  # /mcp's tenancy mode: a path outside the subject's scope fails, never defaults
    today = dq._day(w["today"])
    tasks = [fill(t, w) for t in tasks]
    scores, skipped = anyio.run(lambda: run_all(
        tasks, facts, today=today, subject=subject, run_tool=dq.tool_runner(subject), repeat=args.repeat,
        model=args.model, effort=args.effort, max_tokens=args.max_tokens, judge_model=args.judge_model,
        judge_effort=args.judge_effort, judge_max_tokens=args.judge_max_tokens, budget=args.budget, out=out,
    ))
    dq._write_json(out / "report.json", {"meta": meta, "scores": [s.model_dump(mode="json") for s in scores],
                                         "skipped": skipped})
    markdown = render_markdown(tasks, scores, skipped, model=args.model, effort=args.effort,
                               judge_model=args.judge_model, judge_effort=args.judge_effort, repeat=args.repeat,
                               today=today.isoformat(), notes=meta["notes"])
    (out / "report.md").write_text(markdown, encoding="utf-8")
    print(markdown)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
