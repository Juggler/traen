"""The snapshot: the calling athlete's own training data as an in-memory SQLite database.

The rules every table of it keeps (``dictionary`` says what each column means):

- **The athlete's own rows only.** It is built inside the athlete's scope (``use_athlete``, entered
  by the tool before the session begins), through the ORM and the core reads the athlete's other
  surfaces use, so row-level security scopes every read; nothing here filters by athlete. The
  database's athlete is checked against the scope's before anything is read or served from the cache.
- **One instant.** One read-only, REPEATABLE READ transaction reads the athlete's data version
  (``athlete_data_versions``) and every table, so the snapshot holds the data as it stood when the
  version was read, whatever a sync writes meanwhile.
- **Cached by version.** Kept in process memory as ``Connection.serialize()`` bytes, one entry per
  athlete (at most ``CACHED_ATHLETES``, and at most ``CACHE_BYTES`` in all, the least recently
  used leaving first), keyed by the athlete, the data version, ``SNAPSHOT_BUILD``,
  the athlete's today and zone, and how it holds illness. Every committed write to the athlete's
  data moves the version (the ``bump_athlete_data_version`` trigger, ``traen.pages.cache``; a plan
  item write included), so the next query rebuilds;
  a write during a build lands in a later version, never in this one. Raise ``SNAPSHOT_BUILD``
  when a table or a rule here changes. Each query deserializes a fresh connection
  (``sqlite_run``); nothing touches disk.
- **The same numbers as the athlete's other reads.** Days are the athlete's local days
  (``athlete_day``); the effort and feel resolve through ``efficiency.resolve_effort``, EF and
  decoupling through ``efficiency``, a swim's pace through ``swim_pace`` (the stored one), the fitness
  curve is ``load.compute_load_curve`` over the whole history (what ``training_load`` reads), wellness
  rows come through ``wellness_view.fetch_wellness_observations`` (a negative sentinel is no reading;
  today's whole-day aggregates are the day so far and are left out), plan status through the week's
  matching (``week.get_planned_summary``), whose link is the one ``activities.planned_session_id``
  carries. Thresholds come only from the selection pipeline, as its one status per anchor
  (``anchor_statuses``, what ``thresholds`` states), sampled at each month start over the last
  ``THRESHOLD_MONTHS`` months and today; peak efforts leave out what
  the duration curve leaves out (``BLOCKING_ANOMALIES``, a run's speed spike, a time faster than
  the world record). A run's shoe and a shoe's distance are ``traen.shoes.store``'s (``run_shoes``,
  ``shoe_totals``), what Profile shows (WORKLOG D244); a logged strength set against its planned set is the session
  view's comparison (``strength_execution``; WORKLOG D257).
- **No athlete words.** The only free text is ``activities.title``, ``planned_sessions.title`` and
  ``strength_sets.exercise``, cut to ``TITLE_CHARS``, ``shoes.name`` (at most 60 characters, its table's
  check) and ``estimates.evidence``, an AI agent's words, which the advisors' export leaves out (WORKLOG
  D318); notes are a ``has_notes`` flag, and a strength set's notes are not read. The one field no other read serves is
  Garmin's ``deviceId`` (``activities.device``).
- **Illness by its id alone** (WORKLOG D221). ``days.illness_id`` is the recorded illness whose days
  hold the day, by the one rule (``traen.plan.items_read.illness_spans`` and ``ill_days``), never its
  text. The plan store is fenced from the read-only role, so a snapshot is built three ways, each its
  own cache entry: ``read``; ``not_read`` where the role cannot read the store (the column is
  dropped and the answer's note says so); ``left_out`` for the advisors' export
  (``traen db export-snapshot``, D208: training numbers only), which never reads the store and drops
  the column and its dictionary row.
- **NULL is unmeasured**, never 0, and a unit ends a column's name. A self-report or import given no clock
  time has none (``activity_clock.untimed``: its stored noon is a placeholder), so its ``start_local`` and
  ``end_local`` are NULL; an activity's end is ``activity_clock.clocked_end``'s, the elapsed time counted, and a
  night's sleep start and end ``wellness_view.sleep_windows``' (WORKLOG D237).

Cost: a handful of bulk reads (the activity history, the raw rows' type, device and clock, the reports,
the weather temperatures, the laps, the peaks, the wellness rows, the plan, the shoes; a strength log is
its activity row's own column), one plan matching
per planned week and the threshold pipeline per sample, its sources read in one batch
(``prime_threshold_reads``); no read per activity. Each build logs one
``training_query.snapshot_built`` line with its time and row counts.
"""

from __future__ import annotations

import datetime as dt
import sqlite3
import time
import uuid
from collections import OrderedDict
from typing import Any, Literal, NamedTuple

import structlog
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from traen.analytics.activity_clock import clocked_end, raw_clocks
from traen.analytics.activity_history import all_activities
from traen.analytics.ai_estimates import UNITS, read_ai_estimates
from traen.analytics.duration_curve import RUN_MAX_CREDIBLE_SPEED_MS
from traen.analytics.efficiency import decoupling_basis, decoupling_pct, resolve_effort, session_efficiency
from traen.analytics.environment import resolve_activity_conditions
from traen.analytics.intensity_done import primary_basis, zone_minutes
from traen.analytics.load import compute_load_curve
from traen.analytics.overview.fixed_load import moving_seconds
from traen.analytics.sanity import SanityVerdict, check_pace
from traen.analytics.strength_catalogue import kind_of
from traen.analytics.strength_execution import exercise_identity, logged_sets
from traen.analytics.strength_history import StrengthLog, exercise_histories, strength_maxes
from traen.analytics.strength_max import reps_left
from traen.analytics.swim_pace import swim_pace_s_per_100m
from traen.analytics.sync_health import last_sync
from traen.analytics.threshold_state.candidates import BLOCKING_ANOMALIES, prime_threshold_reads
from traen.analytics.threshold_state.status import AnchorStatus, anchor_statuses
from traen.analytics.training_query.dictionary import (
    FUTURE_DAYS,
    SPORTS,
    TABLES,
    THRESHOLD_MONTHS,
    TITLE_CHARS,
    column_names,
    dictionary_rows,
)
from traen.analytics.training_query.schema import DDL
from traen.analytics.week import get_planned_summary
from traen.analytics.wellness_view import COLUMN_NAMES, fetch_wellness_observations, is_partial_day, sleep_windows
from traen.analytics.zones_view import normalise_as_of
from traen.clock_text import clock_seconds
from traen.db.context import current_athlete_id
from traen.db.identity import ATHLETE_ID_DEFAULT
from traen.db.models import (
    ActivityResult,
    ActivitySplit,
    PeakEffort,
    RawActivity,
    WellnessMetric,
    WellnessStatus,
)
from traen.db.page_cache_models import AthleteDataVersion
from traen.db.shoe_models import Shoe
from traen.enums import SportType
from traen.interactions.session_report import reports_by_raw_id
from traen.memo import analytics_memo
from traen.plan.dates import iso_week_of, monday_of, weekday_abbr
from traen.plan.items_read import ill_days, illness_spans, items_readable
from traen.plan.loader import load_all_weeks
from traen.plan.match_source import planned_session_to_dict
from traen.schemas.conditions import NOT_OUTDOOR_TYPE_KEYS, ConditionsState
from traen.schemas.plan_vocabulary import EFFECTIVE_INTENSITY_FIELD
from traen.schemas.strap_hr import strap_hr_of
from traen.shoes.store import run_shoes, shoe_totals
from traen.timezone import athlete_day, athlete_local, athlete_today, athlete_zone, zone_label
from traen.transformers.base import LENGTH_SPLIT_TYPE, is_length_split

logger = structlog.get_logger(__name__)

#: Raise when a table, a column or a rule of the snapshot changes: a cached snapshot of another
#: build is never served.
SNAPSHOT_BUILD = 11
#: ``strength_exercises``' estimate columns, each with the ``strength_max.Estimate`` field it holds.
_ESTIMATE_COLUMNS = (("1rm", "one"), ("1rm_low", "one_low"), ("1rm_high", "one_high"),
                     ("3rm", "three"), ("3rm_low", "three_low"), ("3rm_high", "three_high"))
#: A clock time's format: the athlete's local date and minute.
_CLOCK = "%Y-%m-%d %H:%M"
CACHED_ATHLETES = 8
CACHE_BYTES = 128 * 1024 * 1024

#: The (sport, effort) pairs the duration curve reads: a ride's power, a run's pace.
_CURVE_EFFORTS = frozenset({("bike", "power"), ("run", "pace")})
#: The date column a table's span reads, for the 0-row answer: the first of these the table has (one with
#: none counts its rows).
_SPAN_DATES = ("date", "morning_date", "valid_from", "week_start")


#: How a snapshot holds the recorded illnesses (the module docstring).
IllnessMode = Literal["read", "not_read", "left_out"]


class Snapshot(NamedTuple):
    key: tuple
    data: bytes
    today: dt.date
    zone: str
    #: When the snapshot's transaction read the data, on the athlete's clock.
    read_at: dt.datetime
    #: The last sync that finished (``sync_health.last_sync``), on the athlete's clock; None before the first.
    last_sync: dt.datetime | None
    #: Each table's date span and row count, as the 0-row answer prints it.
    spans: dict[str, str]
    #: How it holds illness (the module docstring): read, not_read or left_out.
    illness: IllnessMode = "read"


_CACHE: OrderedDict[uuid.UUID, Snapshot] = OrderedDict()

#: What the answer's note says of a snapshot built where the role cannot read the plan store.
ILLNESS_NOT_READ_NOTE = "days.illness_id left out: this connection's role cannot read the plan store"
#: The column a snapshot without the plan store drops, with its dictionary row.
_ILLNESS_COLUMN = ("days", "illness_id")
#: What each mode drops: the export also an AI agent's words, which may retell the athlete's (D208: numbers only).
_DROPPED: dict[IllnessMode, frozenset[tuple[str, str]]] = {
    "read": frozenset(),
    "not_read": frozenset({_ILLNESS_COLUMN}),
    "left_out": frozenset({_ILLNESS_COLUMN, ("estimates", "evidence")}),
}


def clear_cache() -> None:
    """Forget every cached snapshot (a test's clean start)."""
    _CACHE.clear()


def current_snapshot(session: Session, *, illness: bool = True) -> Snapshot:
    """The athlete in scope's snapshot at its current data version: the cached one when the
    version, build, day, zone and illness mode still match, else a new build. ``session`` must not
    have begun its transaction: this opens it read-only and REPEATABLE READ. ``illness`` False is
    the export's: the plan store is never read and ``days.illness_id`` is left out; True reads it
    where the role can (``items_readable``), else leaves it out as ``not_read``."""
    athlete_id = current_athlete_id()
    # The scope's zone first: its read of the athlete row runs on a connection of its own, before
    # this transaction takes one.
    zone = athlete_zone()
    session.connection(execution_options={"isolation_level": "REPEATABLE READ", "postgresql_readonly": True})
    version_of_me = select(AthleteDataVersion.version).where(
        AthleteDataVersion.athlete_id == ATHLETE_ID_DEFAULT
    ).scalar_subquery()
    stamped, version = session.execute(
        select(func.current_setting("app.athlete_id"), func.coalesce(version_of_me, 0))
    ).one()
    if stamped != str(athlete_id):
        raise RuntimeError("the transaction's athlete is not the scope's: the scope was entered too late")
    today = athlete_today(zone)
    mode: IllnessMode = ("read" if items_readable(session) else "not_read") if illness else "left_out"
    key = (int(version), SNAPSHOT_BUILD, today, zone_label(zone), mode)
    cached = _CACHE.get(athlete_id)
    if cached is not None and cached.key == key:
        _CACHE.move_to_end(athlete_id)
        return cached
    snapshot = _build(session, key, today, zone, mode)
    _CACHE[athlete_id] = snapshot
    _CACHE.move_to_end(athlete_id)
    while len(_CACHE) > CACHED_ATHLETES or (
        len(_CACHE) > 1 and sum(len(s.data) for s in _CACHE.values()) > CACHE_BYTES
    ):
        _CACHE.popitem(last=False)
    return snapshot


def _build(session: Session, key: tuple, today: dt.date, zone: dt.tzinfo, mode: IllnessMode) -> Snapshot:
    started = time.perf_counter()
    read_at = dt.datetime.now(dt.timezone.utc).astimezone(zone)
    # A fresh request memo in bulk mode: every windowed read below is a slice of one load, read in this
    # session, inside this transaction.
    with analytics_memo():
        tables, synced = _collect(session, today, zone, illness=mode == "read", agent_words=mode != "left_out")
    dropped = _DROPPED[mode]
    conn = sqlite3.connect(":memory:")
    try:
        conn.executescript(DDL)
        for table, column in sorted(dropped):
            conn.execute(f"ALTER TABLE {table} DROP COLUMN {column}")  # the names are this module's
        for name, rows in tables.items():
            _insert(conn, name, rows, dropped)
        conn.executemany(
            f"INSERT INTO data_dictionary VALUES ({', '.join('?' * len(column_names('data_dictionary')))})",
            [row for row in dictionary_rows() if (row[0], row[1]) not in dropped],
        )
        conn.commit()
        spans = _spans(conn)
        data = conn.serialize()
    finally:
        conn.close()
    logger.info(
        "training_query.snapshot_built", ms=round((time.perf_counter() - started) * 1000), bytes=len(data),
        sqlite=sqlite3.sqlite_version, rows={name: len(rows) for name, rows in tables.items()},
    )
    return Snapshot(
        key=key, data=data, today=today, zone=zone_label(zone), read_at=read_at,
        last_sync=athlete_local(synced, zone) if synced is not None else None, spans=spans, illness=mode,
    )


def _insert(
    conn: sqlite3.Connection, table: str, rows: list[dict[str, Any]], dropped: frozenset[tuple[str, str]],
) -> None:
    """Insert ``rows`` by the table's dictionary columns, less those ``dropped``. A row with a column
    more or less than the table has fails the build: the dictionary and the builder never drift
    apart silently."""
    columns = [c for c in column_names(table) if (table, c) not in dropped]
    wanted = set(columns)
    values = []
    for row in rows:
        if row.keys() != wanted:
            raise KeyError(f"{table}: a row's columns differ from the table's by {sorted(row.keys() ^ wanted)}")
        values.append(tuple(row[c] for c in columns))
    conn.executemany(f"INSERT INTO {table} ({', '.join(columns)}) VALUES ({', '.join('?' * len(columns))})", values)


def _spans(conn: sqlite3.Connection) -> dict[str, str]:
    spans: dict[str, str] = {}
    for table in (t.name for t in TABLES):
        column = next((c for c in _SPAN_DATES if c in column_names(table)), None)
        if column is None:
            (count,) = conn.execute(f"SELECT count(*) FROM {table}").fetchone()
            spans[table] = f"{count:,} rows"
            continue
        first, last, count = conn.execute(f"SELECT min({column}), max({column}), count(*) FROM {table}").fetchone()
        spans[table] = f"{first} … {last}, {count:,} rows" if count else "no rows"
    return spans


# ── what the snapshot reads ─────────────────────────────────────────────────


class _Raw(NamedTuple):
    key: str
    provider: str
    type_key: str | None
    source: str
    device: str | None


def _collect(
    session: Session, today: dt.date, zone: dt.tzinfo, *, illness: bool, agent_words: bool,
) -> tuple[dict[str, list[dict]], dt.datetime | None]:
    activities = all_activities(session)
    raws = _raw_facts(session)
    day_of = {a.id: athlete_day(a.started_at, zone) for a in activities}
    planned, links, last_planned = _planned_rows(session, today)
    first = min(day_of.values(), default=today)
    start, end = min(first, today), max(today + dt.timedelta(days=FUTURE_DAYS), last_planned)
    ill = ill_days(illness_spans(session, today=today), start, end, today=today) if illness else None
    shoes, shoe_of = _shoe_rows(session, zone)
    strength = _strength_logs(session, activities, raws, links, day_of)
    tables = {
        "days": _day_rows(start, end, today, ill),
        "activities": _activity_rows(session, activities, raws, links, zone, shoe_of),
        **_split_rows(session, activities, raws),
        "zones": _zone_rows(activities, raws, day_of),
        "wellness": _wellness_rows(session, today, zone),
        "fitness": _fitness_rows(activities, first, today),
        "planned_sessions": planned,
        "thresholds": _threshold_rows(session, today),
        "estimates": _estimate_rows(session, words=agent_words),
        "peak_efforts": _peak_rows(session, activities, raws, zone),
        "shoes": shoes,
        "strength_sets": _strength_rows(strength),
        "strength_exercises": _exercise_rows(session, strength, today),
    }
    finished = last_sync(session).finished
    return tables, finished.completed_at if finished is not None else None


def _calendar(day: dt.date) -> dict[str, str]:
    return {"weekday": weekday_abbr(day), "iso_week": iso_week_of(day), "week_start": monday_of(day).isoformat()}


def _clip(text: str | None) -> str | None:
    if not text:
        return None
    return " ".join(text.split())[:TITLE_CHARS] or None


def _r(value: float | None, digits: int = 1) -> float | None:
    return None if value is None else round(float(value), digits)


def _day_rows(start: dt.date, end: dt.date, today: dt.date, ill: dict[dt.date, str] | None) -> list[dict]:
    """One row per day; with ``ill`` (each ill day's illness id), its ``illness_id``, else none."""
    rows = []
    for day in (start + dt.timedelta(days=i) for i in range((end - start).days + 1)):
        row = {"date": day.isoformat(), **_calendar(day), "is_today": int(day == today), "is_future": int(day > today)}
        if ill is not None:
            row["illness_id"] = ill.get(day)
        rows.append(row)
    return rows


def _raw_facts(session: Session) -> dict[uuid.UUID, _Raw]:
    """Each raw row's key, provider, Garmin activity type, how it was recorded and its device (one read of four
    JSON fields, never the payloads)."""
    data = RawActivity.raw_data
    rows = session.execute(
        select(
            RawActivity.id, RawActivity.provider_activity_id, RawActivity.provider,
            data["activityType"]["typeKey"].as_string(), data["manualActivity"].as_string(),
            data["source"].as_string(), data["deviceId"].as_string(),
        )
    )
    facts: dict[uuid.UUID, _Raw] = {}
    for raw_id, key, provider, type_key, typed_in, source, device in rows:
        if provider == "manual":
            how, type_key, device = ("import" if source == "import" else "self_report"), None, None
        else:
            how = "typed_in" if typed_in == "true" else "device"
        facts[raw_id] = _Raw(key, provider, type_key or None, how, device or None)
    return facts


def _activity_rows(
    session: Session, activities: list, raws: dict, links: dict, zone: dt.tzinfo,
    shoe_of: dict[tuple[str, str], tuple[str, str]],
) -> list[dict]:
    reports = reports_by_raw_id(session, [a.raw_activity_id for a in activities])
    clocks = raw_clocks(session)
    temperatures = dict(session.execute(select(ActivityResult.id, ActivityResult.weather["temp_c"].as_float())).all())
    rows = []
    for a in activities:
        raw = raws[a.raw_activity_id]
        report = reports.get(a.raw_activity_id)
        effort = resolve_effort(a, report)
        efficiency = session_efficiency(a, report)
        start = athlete_local(a.started_at, zone)
        end = clocked_end(a, clocks)  # None for a self-report or import given no clock time
        sport = a.sport_type.value
        seconds = moving_seconds(a)
        km = a.distance_km if a.distance_km and a.distance_km > 0 else None
        temperature = temperatures.get(a.id)
        conditions = resolve_activity_conditions(
            type_key=raw.type_key, provider=raw.provider,
            weather={"temp_c": temperature} if temperature is not None else None, has_gps=False,
        )
        rows.append({
            "activity_key": raw.key,
            "date": start.date().isoformat(),
            "start_local": start.strftime(_CLOCK) if end is not None else None,
            "end_local": athlete_local(end, zone).strftime(_CLOCK) if end is not None else None,
            **_calendar(start.date()),
            "sport": sport,
            "sub_sport": raw.type_key,
            "indoor": None if raw.type_key is None else int(raw.type_key in NOT_OUTDOOR_TYPE_KEYS),
            "source": raw.source,
            "device": raw.device,
            "title": _clip(a.title),
            "duration_min": a.duration_minutes,
            "moving_min": _r(a.moving_duration_s / 60.0) if a.moving_duration_s else None,
            "distance_km": a.distance_km,
            "load": a.load_score,
            "load_basis": a.load_basis.value if a.load_basis is not None else None,
            "hr_load": a.hr_load_score,
            "intensity_ratio": a.intensity_ratio,
            "data_tier": a.data_tier,
            "avg_hr_bpm": a.avg_hr,
            "max_hr_bpm": a.max_hr,
            "hr_source": a.hr_source.value if a.hr_source is not None else None,
            "hr_measured_min": _r(strap.measured_s / 60) if (strap := strap_hr_of(a.strap_hr)) is not None else None,
            "avg_power_w": a.avg_power,
            "normalized_power_w": a.weighted_power,
            "max_power_w": a.max_power_activity,
            "pace_s_per_km": _r(seconds / km) if sport == "run" and km and seconds else None,
            "pace_s_per_100m": _r(swim_pace_s_per_100m(a)),
            "avg_cadence_per_min": a.avg_cadence,
            "elevation_gain_m": a.elevation_gain_m,
            "decoupling_pct": decoupling_pct(a),
            "decoupling_basis": decoupling_basis(a),
            "efficiency_factor": efficiency.efficiency_factor,
            "ef_basis": efficiency.ef_basis,
            "rpe": effort.rpe,
            "rpe_source": effort.rpe_source,
            "feel": effort.feel,
            "effort_label": report.effort_label if report is not None else None,
            "fresh": int(report.fresh) if report is not None and report.fresh is not None else None,
            "reserve_min": report.minutes_in_reserve if report is not None else None,
            "planned_session_id": links.get(str(a.id)),
            "has_notes": int(bool(a.athlete_notes) or bool(report is not None and report.notes)),
            "flags": ",".join(str(code) for code in a.anomalies) if isinstance(a.anomalies, list) and a.anomalies
            else None,
            "aerobic_te": a.aerobic_te,
            "anaerobic_te": a.anaerobic_te,
            "temperature_c": conditions.temp_c if conditions.state is ConditionsState.OBSERVED else None,
            **dict(zip(("shoe_id", "shoe_source"), shoe_of.get((raw.provider, raw.key), (None, None)), strict=True)),
        })
    return rows


def _shoe_rows(session: Session, zone: dt.tzinfo) -> tuple[list[dict], dict[tuple[str, str], tuple[str, str]]]:
    """Every shoe, retired ones included, with its distance and runs as Profile counts them (``shoe_totals``),
    and each live run's derived shoe and its source by provider and key (``run_shoes``): the shoes and the runs
    read once, for both. No shoe, no reads."""
    shoes = list(session.execute(select(Shoe).order_by(Shoe.counts_from, Shoe.id)).scalars())
    if not shoes:
        return [], {}
    runs = run_shoes(session)
    totals = shoe_totals(session, shoes=shoes, runs=runs).shoes
    rows = [{
        "shoe_id": str(shoe.id), "name": shoe.name, "shoe_type": shoe.shoe_type.value,
        "counts_from": shoe.counts_from.isoformat(),
        "retired_on": athlete_day(shoe.retired_at, zone).isoformat() if shoe.retired_at is not None else None,
        "starting_km": _r(shoe.starting_km, 2), "distance_km": _r(totals[shoe.id].km, 2), "runs": totals[shoe.id].runs,
    } for shoe in shoes]
    shoe_of = {(run.provider, run.activity_key): (str(run.shoe_id), run.source.value)
               for run in runs if run.shoe_id is not None and run.source is not None}
    return rows, shoe_of


def _strength_logs(session: Session, activities: list, raws: dict, links: dict, day_of: dict) -> list[StrengthLog]:
    """The activities that hold a set log (``ActivityResult.strength_sets``), oldest first. When the activity
    completed a planned strength session, each set is joined to its planned set as ``strength_execution.logged_sets``
    joins them (the session view's comparison), and what the log left to the plan is its planned set's exact value.
    A malformed stored entry is skipped, as every read of the log skips it. No log, no plan read."""
    logged = sorted((a for a in activities if a.strength_sets), key=lambda a: a.started_at)
    if not logged:
        return []
    planned = {stored.id: stored for week in load_all_weeks(session) for stored in week.sessions if stored.id}
    return [StrengthLog(day_of[a.id], raws[a.raw_activity_id].key, session_id := links.get(str(a.id)),
                        logged_sets(planned.get(session_id), a.strength_sets)) for a in logged]


def _strength_rows(logs: list[StrengthLog]) -> list[dict]:
    """One row per logged strength set: the log, the prescription beside it and the outcome, a range never collapsed
    (NULL). A set's notes are never read (WORKLOG D257)."""
    rows: list[dict] = []
    for log in logs:
        for value in log.sets:
            actual, target = value.done, value.target
            effort, left = actual.actual_effort, reps_left(value)
            kind = kind_of(actual.program_exercise_id, actual.title)
            rows.append({
                "activity_key": log.activity_key, "date": log.day.isoformat(),
                "block_index": actual.block_index, "item_index": actual.item_index, "set_index": actual.set_index,
                "exercise": _clip(actual.title),
                "exercise_id": exercise_identity(actual.program_exercise_id, actual.prescription_id),
                "body_part": kind.body_part, "movement": kind.movement, "warm_up": int(kind.warm_up),
                "status": actual.status, "outcome": value.outcome, "mode": actual.mode, "side": actual.side,
                "reps": actual.actual_reps,
                "time_s": actual.actual_seconds,
                "load": actual.actual_load,
                "load_unit": actual.load_unit, "load_semantics": actual.load_semantics,
                "from_plan": int(value.from_plan),
                "effort": effort.value if effort is not None else None,
                "effort_scale": effort.mode if effort is not None else None,
                "reps_left": left[0] if left is not None else None,
                "reps_left_from": left[1] if left is not None else None,
                "target_reps_min": target.target_reps_min if target is not None else None,
                "target_reps_max": target.target_reps_max if target is not None else None,
                "target_time_s": target.target_seconds if target is not None else None,
                "target_load_min": target.target_load_min if target is not None else None,
                "target_load_max": target.target_load_max if target is not None else None,
            })
    return rows


def _exercise_rows(session: Session, logs: list[StrengthLog], today: dt.date) -> list[dict]:
    """One row per exercise (``strength_history.exercise_histories``), warm-ups left out."""
    rows = []
    for history in exercise_histories(logs, strength_maxes(session) if logs else ()):
        if history.kind.warm_up:
            continue
        best, tested, now = history.best, history.tested, history.estimate(today)
        rows.append({
            "exercise_id": history.exercise_id, "exercise": _clip(history.title),
            "body_part": history.kind.body_part, "movement": history.kind.movement,
            "sessions": len(history.days), "sets": sum(len(day.sets) for day in history.days),
            "first_date": history.days[0].log.day.isoformat(), "last_date": history.days[-1].log.day.isoformat(),
            "load_unit": history.unit,
            "best_load": best.load if best else None, "best_reps": best.reps if best else None,
            "best_date": best.day.isoformat() if best else None,
            **{f"est_{column}": _r(getattr(now, field)) if now else None for column, field in _ESTIMATE_COLUMNS},
            "est_from": history.evidence[-1].basis if now else None,
            "est_last_date": history.evidence[-1].day.isoformat() if now else None,
            "tested_1rm": tested.load if tested else None,
            "tested_date": tested.day.isoformat() if tested else None,
            "testable": int(history.kind.testable),
        })
    return rows


def _split_rows(session: Session, activities: list, raws: dict) -> dict[str, list[dict]]:
    """Every split in one read: the laps, and the pool lengths apart (``is_length_split``)."""
    key_of = {a.id: raws[a.raw_activity_id].key for a in activities}
    s = ActivitySplit
    rows = session.execute(
        select(
            s.activity_result_id, s.split_type, s.lap_trigger, s.stream_offset_s, s.duration_seconds,
            s.distance_meters, s.avg_pace, s.avg_hr, s.max_hr, s.avg_power, s.max_power, s.normalized_power,
            s.avg_cadence, s.elevation_gain_m, s.elevation_loss_m, s.dominant_zone, s.stroke_count, s.swim_stroke,
        ).order_by(s.activity_result_id, s.split_order)
    )
    laps: list[dict] = []
    lengths: list[dict] = []
    counts: dict[tuple[uuid.UUID, bool], int] = {}
    for split in rows:
        key = key_of.get(split.activity_result_id)
        if key is None:
            continue
        length = is_length_split(split.split_type)
        number = counts[(split.activity_result_id, length)] = counts.get((split.activity_result_id, length), 0) + 1
        if length:
            idle = split.split_type != LENGTH_SPLIT_TYPE
            lengths.append({
                "activity_key": key, "length": number, "idle": int(idle), "start_offset_s": split.stream_offset_s,
                "duration_s": split.duration_seconds, "distance_m": None if idle else split.distance_meters,
                "stroke_count": split.stroke_count, "stroke": split.swim_stroke,
            })
            continue
        pace = clock_seconds(split.avg_pace)
        laps.append({
            "activity_key": key, "lap": number, "kind": split.split_type, "trigger": split.lap_trigger,
            "start_offset_s": split.stream_offset_s, "duration_s": split.duration_seconds,
            "distance_m": split.distance_meters, "pace_s_per_km": float(pace) if pace else None,
            "avg_hr_bpm": split.avg_hr, "max_hr_bpm": split.max_hr, "avg_power_w": split.avg_power,
            "max_power_w": split.max_power, "normalized_power_w": split.normalized_power,
            "avg_cadence_per_min": split.avg_cadence, "elevation_gain_m": split.elevation_gain_m,
            "elevation_loss_m": split.elevation_loss_m, "dominant_zone": split.dominant_zone,
        })
    return {"laps": laps, "swim_lengths": lengths}


def _zone_rows(activities: list, raws: dict, day_of: dict) -> list[dict]:
    """Each activity's stored zone minutes on both bases, its one basis marked (``intensity_done.primary_basis``,
    the rule the dose's intensity done counts on)."""
    rows = []
    for a in activities:
        bases = zone_minutes(a)
        if not bases:
            continue
        primary = primary_basis(a, has_hr="hr" in bases, has_power="power" in bases)
        for basis, zones in bases.items():
            for zone, minutes in zones.items():
                rows.append({
                    "activity_key": raws[a.raw_activity_id].key, "date": day_of[a.id].isoformat(),
                    "sport": a.sport_type.value, "basis": basis, "is_primary": int(basis == primary),
                    "zone": str(zone), "time_min": _r(minutes, 2),
                })
    return rows


def _wellness_rows(session: Session, today: dt.date, zone: dt.tzinfo) -> list[dict]:
    """One row per morning with a stored reading, pivoted from every reading on file, with its night's sleep
    window (``wellness_view.sleep_windows``)."""
    by_day: dict[dt.date, dict[WellnessMetric, Any]] = {}
    for reading in fetch_wellness_observations(session, dt.date.min, today):
        by_day.setdefault(reading.date, {})[reading.metric] = reading
    windows = sleep_windows(session, dt.date.min, today)
    rows = []
    for day in sorted(by_day):
        window = windows.get(day)
        row: dict[str, Any] = {
            "morning_date": day.isoformat(), "night_of": (day - dt.timedelta(days=1)).isoformat(), **_calendar(day),
            "sleep_start_local": athlete_local(window.start, zone).strftime(_CLOCK) if window else None,
            "sleep_end_local": athlete_local(window.end, zone).strftime(_CLOCK) if window else None,
        }
        missing = []
        for metric in WellnessMetric:
            column = COLUMN_NAMES[metric.value]
            reading = by_day[day].get(metric)
            value = None
            if reading is None:
                missing.append(f"{column}:{WellnessStatus.UNKNOWN_MISSING_REASON.value}")
            elif reading.status != WellnessStatus.OBSERVED:
                missing.append(f"{column}:{reading.status.value}")
            elif reading.value is None:
                missing.append(f"{column}:{WellnessStatus.UNKNOWN_MISSING_REASON.value}")
            elif is_partial_day(metric.value, day, today):
                missing.append(f"{column}:day_in_progress")
            else:
                value = float(reading.value)
            row[column] = value
        row["missing"] = ", ".join(missing) or None
        rows.append(row)
    return rows


def _fitness_rows(activities: list, first: dt.date, today: dt.date) -> list[dict]:
    """The load curve ``training_load`` reads, all sports and each sport, one row per day."""
    if not activities or first > today:
        return []
    span = (today - first).days + 1
    curves = {"": compute_load_curve(activities, today, lookback_days=span)}
    for sport in SPORTS:
        curves[f"{sport}_"] = compute_load_curve(activities, today, lookback_days=span, sport=SportType(sport))
    rows = []
    for i, point in enumerate(curves[""]):
        row: dict[str, Any] = {"date": point.date.isoformat(), "iso_week": iso_week_of(point.date),
                               "week_start": monday_of(point.date).isoformat()}
        for prefix, curve in curves.items():
            p = curve[i]
            row |= {f"{prefix}load": _r(p.load), f"{prefix}ctl": p.ctl, f"{prefix}atl": p.atl, f"{prefix}tsb": p.tsb}
        rows.append(row)
    return rows


def _planned_rows(session: Session, today: dt.date) -> tuple[list[dict], dict[str, str], dt.date]:
    """The plan's sessions with their status from each week's matching, the activity -> session
    links that matching made (by ``ActivityResult`` id), and the last planned day."""
    rows: list[dict] = []
    links: dict[str, str] = {}
    last = today
    for week in load_all_weeks(session):
        if not week.sessions:
            continue
        entries = {entry.id: entry for entry in get_planned_summary(session, week.iso_week).sessions}
        for stored in week.sessions:
            if not stored.id:
                continue
            match = planned_session_to_dict(week.iso_week, stored)
            day = match["week_start"] + dt.timedelta(days=match["day_of_week"])
            general = (match["generated_data"] or {}).get("general_info") or {}
            entry = entries.get(stored.id)
            done = entry is not None and entry.executed
            if done and entry.matched_activity_id:
                links[entry.matched_activity_id] = stored.id
            last = max(last, day)
            rows.append({
                "session_id": stored.id, "date": day.isoformat(), **_calendar(day), "sport": stored.sport,
                "title": _clip(stored.title), "intent": general.get("workout_type"),
                "intensity": general.get(EFFECTIVE_INTENSITY_FIELD), "planned_min": match["duration_minutes"],
                "status": "done" if done else "planned" if day >= today else "missed",
            })
    return rows, links, last


def _threshold_samples(today: dt.date) -> list[tuple[dt.date, dt.datetime]]:
    """``(day, as_of)`` for each sample: the state at the start of each month start over the last
    ``THRESHOLD_MONTHS`` months, then today as ``thresholds`` reads it (the end of today)."""
    month = today.replace(day=1)
    starts = []
    for back in range(THRESHOLD_MONTHS - 1, -1, -1):
        year, index = divmod(month.year * 12 + month.month - 1 - back, 12)
        starts.append(dt.date(year, index + 1, 1))
    samples = [(day, normalise_as_of(day - dt.timedelta(days=1))) for day in starts]
    samples.append((today, normalise_as_of(today)))
    return samples


def _threshold_rows(session: Session, today: dt.date) -> list[dict]:
    """Each anchor's periods at one value, from the pipeline's one status at each sample
    (``threshold_state.status.anchor_statuses``, the read ``thresholds`` states): a current or provisional
    anchor names the targeting pass's selection, a stale one the best evidence on record, so this table and
    ``thresholds`` never name two values for one anchor on one day (WORKLOG D248)."""
    samples = _threshold_samples(today)
    # Every sample's sources in one batch, as the Stats card's threshold history reads its replays.
    prime_threshold_reads(session, [as_of for _day, as_of in samples])
    seen: dict[tuple[str, str], dict[int, tuple]] = {}
    for index, (_day, as_of) in enumerate(samples):
        for standing in anchor_statuses(session, as_of=as_of).values():
            anchor = standing.anchor
            if standing.status is AnchorStatus.UNSUPPORTED or anchor is None or anchor.value is None:
                continue
            seen.setdefault((standing.sport_word, standing.name), {})[index] = (
                float(anchor.value), anchor.unit, standing.display, standing.status.value,
                anchor.source_type.value if anchor.source_type is not None else None,
                anchor.source_date,
            )
    days = [day for day, _as_of in samples]
    return [
        _threshold_row(sport, anchor, state, start, end)
        for (sport, anchor), states in sorted(seen.items())
        for state, start, end in _periods(days, states)
    ]


def _periods(days: list[dt.date], states: dict[int, tuple]) -> list[tuple[tuple, dt.date, dt.date | None]]:
    """``(state, valid_from, valid_to)`` for each run of one state across the sample ``days`` (the
    state at sample ``i`` is ``states[i]``, absent when none was selected). A period starts at its
    evidence date when that falls on or after the previous sample's day (which read the state as the
    day before it ended, so never saw that day's evidence) and after the start of the period it
    closes, else at its sample's day, and ends the day before the next one starts. So a state the
    previous sample stated keeps its period. A state the next one replaced on its own first day (the
    month-start and today samples share the 1st) never held for a day: it gets no period, so no
    date reads two values."""
    out: list[tuple[tuple, dt.date, dt.date | None]] = []
    period: tuple[tuple, dt.date] | None = None
    for index, day in enumerate(days):
        state = states.get(index)
        if period is not None and state == period[0]:
            continue
        start = None
        if state is not None:
            evidence = state[5]
            seen_late = bool(index and evidence and days[index - 1] <= evidence <= day)
            start = evidence if seen_late and (period is None or evidence > period[1]) else day
        if period is not None:
            end = (start or day) - dt.timedelta(days=1)
            if end >= period[1]:
                out.append((period[0], period[1], end))
        period = (state, start) if state is not None else None
    if period is not None:
        out.append((period[0], period[1], None))
    return out


def _threshold_row(sport: str, anchor: str, state: tuple, valid_from: dt.date, valid_to: dt.date | None) -> dict:
    value, unit, display, status, source, evidence = state
    return {
        "sport": sport, "anchor": anchor, "value": value, "unit": unit, "display": display, "status": status,
        "source": source, "evidence_date": evidence.isoformat() if evidence else None,
        "valid_from": valid_from.isoformat(), "valid_to": valid_to.isoformat() if valid_to else None,
    }


def _estimate_rows(session: Session, *, words: bool) -> list[dict]:
    """Every AI agent's estimate, a row per point (``ai_estimates``); ``words``: with what the agent wrote."""
    return [
        {"date": e.day.isoformat(), "sport": e.sport, "source": e.source, "kind": kind, "point": point,
         "value": value, "unit": UNITS[e.sport], **({"evidence": e.evidence} if words else {})}
        for e in read_ai_estimates(session) for kind, held in (("curve", e.curve), ("zone", e.zones))
        for point, value in held.items()
    ]


def _peak_rows(session: Session, activities: list, raws: dict, zone: dt.tzinfo) -> list[dict]:
    """Every peak effort the duration curve would count (``duration_curve._efforts``): a ride's power
    and a run's pace only (a run's power or a ride's speed is not on the curve), none from a
    recording with a ``BLOCKING_ANOMALIES`` code (the athlete's flag among them), none from a run
    whose speed spiked past ``RUN_MAX_CREDIBLE_SPEED_MS``, no run time faster than the world record."""
    by_id = {a.id: a for a in activities}
    p = PeakEffort
    rows = []
    for peak in session.execute(
        select(p.activity_result_id, p.sport_type, p.effort_type, p.duration_seconds, p.distance_meters, p.value,
               p.recorded_at).order_by(p.recorded_at, p.effort_type, p.duration_seconds, p.distance_meters)
    ):
        a = by_id.get(peak.activity_result_id)
        if a is None or (peak.sport_type.value, peak.effort_type) not in _CURVE_EFFORTS:
            continue
        if BLOCKING_ANOMALIES.intersection(a.anomalies or []):
            continue
        pace = peak.effort_type == "pace"
        if peak.sport_type.value == "run" and (a.max_speed_ms or 0.0) > RUN_MAX_CREDIBLE_SPEED_MS:
            continue
        if pace and check_pace("run", peak.distance_meters, peak.value) is SanityVerdict.IMPOSSIBLE:
            continue
        rows.append({
            "activity_key": raws[a.raw_activity_id].key, "date": athlete_day(peak.recorded_at, zone).isoformat(),
            "sport": peak.sport_type.value, "kind": peak.effort_type,
            "duration_s": None if pace else peak.duration_seconds, "distance_m": peak.distance_meters if pace else None,
            "power_w": None if pace else _r(peak.value), "time_s": _r(peak.value) if pace else None,
        })
    return rows
