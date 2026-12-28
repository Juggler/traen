"""``query_training_data``: one read-only SQLite query over the calling athlete's own snapshot.

Seeds two athletes through the store and reads them back through the tool, as the athlete's Claude
would: each sees only its own rows (the cache included), the snapshot keeps its tables' grain and
rules, the answer says what it cut, and the lockdown refuses everything but a read of the snapshot.
"""

from __future__ import annotations

import datetime as dt
import json
import signal
import sqlite3
import statistics
import subprocess
import sys
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import event
from structlog.testing import capture_logs

from tests.traen.activity_fixtures import add_activity
from tests.traen.candidate_fixtures import add_candidate
from tests.traen.mcp_calls import mcp_call
from tests.traen.plan_seed import seed_week
from traen.analytics import duration_curve
from traen.analytics.sanity import SanityVerdict, check_pace
from traen.analytics.training_query import dictionary, schema, service, snapshot, sqlite_run
from traen.app import tools
from traen.app.mcp.toolspec import served_json
from traen.app.surface import use_given_up
from traen.db.context import current_athlete_id, use_athlete
from traen.db.models import (
    METRIC_ATTRIBUTES,
    ActivitySplit,
    AnchorId,
    AnchorSport,
    PeakEffort,
    SyncRun,
    WellnessMetric,
    WellnessObservation,
    WellnessStatus,
)
from traen.db.session import get_engine, open_session
from traen.db.tenancy import provision_user, use_subject
from traen.enums import LoadBasis, SportType
from traen.plan.dates import iso_week_of, monday_of
from traen.refusal import CodedRefused, Refused
from traen.timezone import athlete_local, athlete_today, athlete_zone

ALICE = "github|query-alice"
BOB = "github|query-bob"
LONG_TITLE = "Threshold run along the river with the club and then home the long way round"


@pytest.fixture(autouse=True)
def _fresh_cache():
    snapshot.clear_cache()
    yield
    snapshot.clear_cache()


def _noon(days_ago: int) -> dt.datetime:
    day = dt.datetime.now(dt.UTC).date() - dt.timedelta(days=days_ago)
    return dt.datetime.combine(day, dt.time(12, 0), tzinfo=dt.UTC)


def _wellness(s, day: dt.date, metric: WellnessMetric, value: float | None,
              status: WellnessStatus = WellnessStatus.OBSERVED) -> None:
    unit, source_kind, evidence_tier = METRIC_ATTRIBUTES[metric]
    s.add(WellnessObservation(date=day, metric=metric, status=status, value=value, unit=unit,
                              source_kind=source_kind, evidence_tier=evidence_tier, quality={},
                              source_endpoint="test"))


def _split(s, activity, order: int, **fields) -> None:
    s.add(ActivitySplit(activity_result_id=activity.id, split_order=order, **fields))


def _seed_alice() -> uuid.UUID:
    athlete = provision_user(ALICE)
    with use_athlete(athlete), open_session() as s:
        today = athlete_today()
        run = add_activity(
            s, _noon(3), sport=SportType.RUN, minutes=50, key="a-run-1", title=LONG_TITLE,
            raw_data={"activityType": {"typeKey": "running"}, "deviceId": 3400000002},
            distance_km=10.0, moving_duration_s=2940.0, avg_hr=145, load_score=60.0, load_basis=LoadBasis.HR,
            zone_distribution={"Z1": 10.0, "Z2": 40.0}, athlete_notes="private words",
        )
        _split(s, run, 1, duration_seconds=1450, distance_meters=5000.0, avg_pace="4:50", avg_hr=140)
        _split(s, run, 2, duration_seconds=1550, distance_meters=5000.0, avg_pace="5:10", avg_hr=150)
        swim = add_activity(
            s, _noon(2), sport=SportType.SWIM, minutes=40, key="a-swim-1",
            raw_data={"activityType": {"typeKey": "lap_swimming"}}, distance_km=2.0, moving_duration_s=2400.0,
            avg_pace="20:00", load_score=40.0,
        )
        _split(s, swim, 1, duration_seconds=2400, distance_meters=2000.0, avg_pace="20:00")
        _split(s, swim, 2, duration_seconds=40, distance_meters=50.0, split_type="length", stroke_count=18,
               swim_stroke="freestyle")
        _split(s, swim, 3, duration_seconds=42, distance_meters=50.0, split_type="length", stroke_count=19,
               swim_stroke="freestyle")
        _split(s, swim, 4, duration_seconds=30, distance_meters=None, split_type="length_idle")
        ride = add_activity(
            s, _noon(1), sport=SportType.BIKE, minutes=60, key="a-ride-1",
            raw_data={"activityType": {"typeKey": "virtual_ride"}}, distance_km=30.0, avg_power=200,
            weighted_power=210, avg_hr=140, load_score=70.0, load_basis=LoadBasis.POWER,
            zone_distribution={"Z1": 20.0, "Z2": 40.0}, power_zone_distribution={"Z2": 50.0, "Z3": 10.0},
        )
        glitch = add_activity(
            s, _noon(5), sport=SportType.BIKE, minutes=30, key="a-glitch-1", distance_km=12.0, avg_power=400,
            load_score=50.0, anomalies=["athlete_flagged"],
        )
        for activity, seconds, watts in ((ride, 300, 280.0), (ride, 1200, 250.0), (glitch, 300, 900.0)):
            s.add(PeakEffort(activity_result_id=activity.id, sport_type=SportType.BIKE, effort_type="power",
                             duration_seconds=seconds, distance_meters=None, value=watts,
                             recorded_at=activity.started_at))
        # A run's power is not on the duration curve: it must not read as a ride's best.
        s.add(PeakEffort(activity_result_id=run.id, sport_type=SportType.RUN, effort_type="power",
                         duration_seconds=300, distance_meters=None, value=330.0, recorded_at=run.started_at))
        add_activity(s, _noon(4), sport=SportType.STRENGTH, minutes=30, key="man_alice01", provider="manual",
                     raw_data={"source": "dashboard"}, generated_by="manual")
        _wellness(s, today - dt.timedelta(days=2), WellnessMetric.RESTING_HR, 48.0)
        _wellness(s, today - dt.timedelta(days=2), WellnessMetric.OVERNIGHT_HRV, 61.0)
        _wellness(s, today - dt.timedelta(days=1), WellnessMetric.RESTING_HR, None,
                  WellnessStatus.MISSING_DEVICE_NOT_WORN)
        _wellness(s, today, WellnessMetric.RESTING_HR, 47.0)
        _wellness(s, today, WellnessMetric.STRESS_SCORE, 30.0)
        add_candidate(s, AnchorSport.CYCLING, AnchorId.FTP, 250.0, "W", today - dt.timedelta(days=60))
        add_candidate(s, AnchorSport.CYCLING, AnchorId.FTP, 270.0, "W", today - dt.timedelta(days=15))
    run_day = _noon(3).date()
    with use_athlete(athlete):
        later = athlete_today() + dt.timedelta(days=9)
        seed_week(_week("s_qryrun0001", "Easy Run", run_day, 50), base_revision="new")
        seed_week(_week("s_qrylate001", "Later Run", later, 40), base_revision="new")
    return athlete


def _week(session_id: str, title: str, day: dt.date, minutes: int) -> str:
    return f"""\
iso_week: "{iso_week_of(day)}"
sessions:
  - id: {session_id}
    day: "{day.isoformat()}"
    sport: run
    title: "{title}"
    purpose: easy aerobic
    prescription:
      description: easy
      general_info:
        title: "{title}"
        purpose: easy
        workout_type: easy
        estimated_duration_minutes: {minutes}.0
        difficulty: 3
      session_structure:
        - type: segment
          name: Easy
          intent: work
          activity: run
          prescription:
            mode: time
            time_minutes: {minutes}.0
"""


def _seed_bob() -> uuid.UUID:
    athlete = provision_user(BOB)
    with use_athlete(athlete), open_session() as s:
        add_activity(s, _noon(2), sport=SportType.BIKE, minutes=90, key="b-ride-1", title="Bob's ride",
                     distance_km=45.0, load_score=95.0)
        _wellness(s, athlete_today() - dt.timedelta(days=1), WellnessMetric.RESTING_HR, 70.0)
    return athlete


def _ask(subject: str, sql: str, max_rows: int = 200) -> dict:
    with use_subject(subject):
        return tools.query_training_data(sql, max_rows)


def _rows(subject: str, sql: str) -> list[list]:
    return _ask(subject, sql)["rows"]


@pytest.fixture
def builds(monkeypatch) -> list[uuid.UUID]:
    """The athletes each snapshot build was for, in order."""
    seen: list[uuid.UUID] = []
    real = snapshot._build

    def counted(*args):
        seen.append(current_athlete_id())
        return real(*args)

    monkeypatch.setattr(snapshot, "_build", counted)
    return seen


# ── each athlete sees only its own rows ─────────────────────────────────────


def test_each_athlete_reads_only_its_own_rows():
    _seed_alice()
    _seed_bob()
    alice = {row[0] for row in _rows(ALICE, "SELECT activity_key FROM activities")}
    bob = {row[0] for row in _rows(BOB, "SELECT activity_key FROM activities")}
    assert alice == {"a-run-1", "a-swim-1", "a-ride-1", "a-glitch-1", "man_alice01"}
    assert bob == {"b-ride-1"}
    assert _rows(BOB, "SELECT resting_hr_bpm FROM wellness") == [[70.0]]
    assert _rows(BOB, "SELECT count(*) FROM laps") == [[0]]
    assert _rows(BOB, "SELECT count(*) FROM planned_sessions") == [[0]]


def test_the_cache_serves_each_athlete_its_own_snapshot_until_its_version_moves(builds):
    alice, bob = _seed_alice(), _seed_bob()
    assert len(_rows(ALICE, "SELECT * FROM activities")) == 5
    assert len(_rows(ALICE, "SELECT * FROM activities")) == 5
    assert builds == [alice]  # the same version is served from the cache

    for _ in range(2):  # interleaved: each keeps its own entry
        assert {r[0] for r in _rows(BOB, "SELECT activity_key FROM activities")} == {"b-ride-1"}
        assert "b-ride-1" not in {r[0] for r in _rows(ALICE, "SELECT activity_key FROM activities")}
    assert builds == [alice, bob]

    with use_athlete(alice), open_session() as s:  # a committed write moves Alice's version
        add_activity(s, _noon(0), sport=SportType.RUN, minutes=20, key="a-run-2", distance_km=4.0)
    assert "a-run-2" in {r[0] for r in _rows(ALICE, "SELECT activity_key FROM activities")}
    assert {r[0] for r in _rows(BOB, "SELECT activity_key FROM activities")} == {"b-ride-1"}
    assert builds == [alice, bob, alice]


def test_the_cache_keeps_to_its_byte_cap_newest_first(monkeypatch, builds):
    alice, bob = _seed_alice(), _seed_bob()
    monkeypatch.setattr(snapshot, "CACHE_BYTES", 1)  # any two snapshots are over it
    _rows(ALICE, "SELECT count(*) FROM days")
    _rows(BOB, "SELECT count(*) FROM days")
    assert list(snapshot._CACHE) == [bob]  # the newest stays, however large
    _rows(ALICE, "SELECT count(*) FROM days")
    assert builds == [alice, bob, alice]


def test_a_write_during_a_build_reaches_the_next_snapshot_not_this_one(monkeypatch, builds):
    alice = _seed_alice()
    real = snapshot._collect

    def write_then_collect(session, *args, **kwargs):
        with use_athlete(alice), open_session() as other:  # a sync committing mid-build
            add_activity(other, _noon(0), sport=SportType.RUN, minutes=25, key="a-mid-build", distance_km=5.0)
        monkeypatch.setattr(snapshot, "_collect", real)
        return real(session, *args, **kwargs)

    monkeypatch.setattr(snapshot, "_collect", write_then_collect)
    keys = {r[0] for r in _rows(ALICE, "SELECT activity_key FROM activities")}
    assert "a-mid-build" not in keys
    assert "a-mid-build" in {r[0] for r in _rows(ALICE, "SELECT activity_key FROM activities")}
    assert len(builds) == 2


def test_a_build_reads_in_one_transaction_with_no_read_per_activity():
    """Once the scope has its zone (read from the athlete row, before the transaction), one pooled
    connection serves the whole build, and adding activities with laps adds no statement: every
    table is a bulk read."""
    alice = _seed_alice()
    engine = get_engine()
    counts = {"statements": 0, "checkouts": 0}

    def statement(*_args):
        counts["statements"] += 1

    def checkout(*_args):
        counts["checkouts"] += 1

    def measure() -> tuple[int, int]:
        snapshot.clear_cache()
        counts.update(statements=0, checkouts=0)
        try:
            with use_athlete(alice):
                athlete_zone()
                event.listen(engine, "before_cursor_execute", statement)
                event.listen(engine.pool, "checkout", checkout)
                with open_session() as s:
                    snapshot.current_snapshot(s)
        finally:
            for target, name, listener in ((engine, "before_cursor_execute", statement),
                                           (engine.pool, "checkout", checkout)):
                if event.contains(target, name, listener):
                    event.remove(target, name, listener)
        return counts["statements"], counts["checkouts"]

    first = measure()
    with use_athlete(alice), open_session() as s:
        for i in range(6):
            more = add_activity(s, _noon(10 + i), sport=SportType.OTHER, minutes=30, key=f"a-more-{i}",
                                distance_km=6.0, zone_distribution={"Z1": 30.0})
            _split(s, more, 1, duration_seconds=1800, distance_meters=6000.0, avg_pace="5:00")
    second = measure()
    assert first[1] == second[1] == 1
    assert first[0] == second[0]


# ── the answer ──────────────────────────────────────────────────────────────


def test_the_note_opens_with_today_and_the_data_time_and_says_when_more_rows_exist():
    _seed_alice()
    answer = _ask(ALICE, "SELECT activity_key FROM activities ORDER BY date", max_rows=2)
    assert len(answer["rows"]) == 2 and answer["columns"] == ["activity_key"]
    assert answer["note"].startswith("today ") and "data read " in answer["note"]
    assert "More rows exist" in answer["note"]
    whole = _ask(ALICE, "SELECT activity_key FROM activities", max_rows=5)
    assert len(whole["rows"]) == 5 and "More rows" not in whole["note"]


def test_at_the_row_cap_the_note_offers_no_more_rows():
    provision_user(ALICE)
    sql = f"WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n WHERE i <= {service.MAX_ROWS}) " \
          "SELECT i FROM n"
    capped = _ask(ALICE, sql, max_rows=service.MAX_ROWS)
    assert len(capped["rows"]) == service.MAX_ROWS and capped["note"].endswith("More rows exist: aggregate in SQL.")
    assert _ask(ALICE, sql)["note"].endswith("More rows exist: aggregate in SQL, or raise max_rows (at most 2,000; it "
                                             "is 200).")


def test_an_answer_is_cut_at_a_row_boundary_at_40000_characters():
    _seed_alice()
    sql = ("WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n WHERE i < 2000) "
           "SELECT i, printf('%0100d', i) AS pad FROM n")
    answer = _ask(ALICE, sql, max_rows=2000)
    assert len(served_json(answer)) <= service.MAX_ANSWER_CHARS
    kept = len(answer["rows"])
    assert 0 < kept < 2000 and answer["rows"][-1][0] == kept
    assert f"{kept:,} rows, cut at the 40,000-character limit" in answer["note"]


def test_no_rows_names_each_tables_span_and_the_queried_tables_columns():
    _seed_alice()
    answer = _ask(ALICE, "SELECT * FROM activities WHERE sport = 'rowing'")
    assert answer["rows"] == [] and "0 rows" in answer["note"]
    assert set(answer["spans"]) == dictionary.TABLE_NAMES
    assert answer["spans"]["activities"].endswith("5 rows")
    assert answer["tables"] == {"activities": dictionary.column_names("activities")}


def test_an_error_names_the_columns_of_the_tables_the_query_named():
    _seed_alice()
    with pytest.raises(CodedRefused) as refused:
        _ask(ALICE, "SELECT pace FROM laps")
    assert refused.value.code == "SQL_ERROR"
    assert "no such column: pace" in str(refused.value) and "pace_s_per_km" in str(refused.value)


def test_a_refusal_names_no_table_a_string_or_a_comment_holds():
    sql = "SELECT date(date, '-7 days'), 'it''s laps' FROM \"activities\" -- by days\n/* zones */ WHERE sport = 'run'"
    assert service.named_tables(sql) == ["activities"]


def test_a_failed_query_logs_its_length_and_digest_never_its_text():
    _seed_alice()
    with capture_logs() as logs, pytest.raises(CodedRefused):
        _ask(ALICE, "SELECT nosuchcolumn FROM activities WHERE title = 'my private words'")
    line = next(entry for entry in logs if entry["event"] == "training_query")
    assert line["error"] == "SQL_ERROR" and line["sql_chars"] > 0 and len(line["sql_sha"]) == 12
    assert "private" not in repr(logs)


def test_a_statement_holding_a_lone_surrogate_is_refused_and_logged_by_its_digest():
    provision_user(ALICE)
    with capture_logs() as logs, pytest.raises(CodedRefused) as refused:
        _ask(ALICE, "SELECT '\ud800'")
    assert refused.value.code == "SQL_REFUSED"
    line = next(entry for entry in logs if entry["event"] == "training_query")
    assert line["error"] == "SQL_REFUSED" and line["sql_chars"] == 10 and len(line["sql_sha"]) == 12


def _waiting() -> int:
    """How many calls wait for their turn now."""
    return service.WAITING_MAX - service._PLACES._value


def _until(predicate, what: str) -> None:
    deadline = time.monotonic() + 20
    while not predicate():
        assert time.monotonic() < deadline, f"never: {what}"
        time.sleep(0.01)


def _logged(logs: list[dict]) -> dict:
    (line,) = [entry for entry in logs if entry["event"] == "training_query"]
    return line


def test_a_call_waits_its_turn_and_the_log_says_how_long():
    _seed_alice()
    with capture_logs() as logs, ThreadPoolExecutor(1) as pool:
        with service._LOCK:  # another query runs
            call = pool.submit(_rows, ALICE, "SELECT 1")
            _until(lambda: _waiting() == 1, "the call waits")
            time.sleep(0.1)
        assert call.result(timeout=60) == [[1]]
    line = _logged(logs)
    assert line["error"] is None and 100 <= line["waited_ms"] <= line["ms"]


def test_a_waiting_call_holds_no_database_connection():
    _seed_alice()
    with ThreadPoolExecutor(1) as pool:
        with service._LOCK:
            call = pool.submit(mcp_call, ALICE, "query_training_data", {"sql": "SELECT 1"})
            _until(lambda: _waiting() == 1, "the call waits")
            _until(lambda: get_engine().pool.checkedout() == 0, "no connection is out while it waits")
        assert call.result(timeout=60)["rows"] == [[1]]


def test_a_wait_that_runs_out_is_refused_and_gives_its_place_back(monkeypatch):
    provision_user(ALICE)
    monkeypatch.setattr(service, "LOCK_WAIT_SECONDS", 0.05)
    with service._LOCK, capture_logs() as logs, pytest.raises(CodedRefused) as refused:
        _ask(ALICE, "SELECT 1")
    assert refused.value.code == "BUSY" and _waiting() == 0
    line = _logged(logs)
    assert line["error"] == "BUSY" and line["waited_ms"] >= 50


def test_a_waiting_call_whose_caller_gives_up_is_refused_then_and_gives_its_place_back():
    provision_user(ALICE)
    gave_up = threading.Event()

    def ask():
        with use_given_up(gave_up.is_set):
            _ask(ALICE, "SELECT 1")

    with ThreadPoolExecutor(1) as pool, service._LOCK:  # another query runs
        call = pool.submit(ask)
        _until(lambda: _waiting() == 1, "the call waits")
        gave_up.set()
        refused = call.exception(timeout=10)  # long before the 30 s are over
    assert isinstance(refused, CodedRefused) and refused.code == "BUSY" and _waiting() == 0


def test_a_call_past_the_ones_that_may_wait_is_refused_at_once():
    provision_user(ALICE)
    for _ in range(service.WAITING_MAX):
        assert service._PLACES.acquire(blocking=False)
    try:
        with service._LOCK, capture_logs() as logs, pytest.raises(CodedRefused) as refused:
            _ask(ALICE, "SELECT 1")
    finally:
        service._PLACES.release(service.WAITING_MAX)
    assert refused.value.code == "BUSY"
    assert _logged(logs)["waited_ms"] < service.LOCK_WAIT_SECONDS * 1000 / 2


def test_direct_calls_are_held_to_the_schema():
    provision_user(ALICE)
    with pytest.raises(Refused):
        _ask(ALICE, "   ")
    with pytest.raises(Refused):
        _ask(ALICE, "SELECT 1", max_rows=2001)


# ── the snapshot's tables ───────────────────────────────────────────────────


def test_activities_carry_their_rules():
    _seed_alice()
    by_key = {r[0]: tuple(r[1:]) for r in _rows(ALICE, (
        "SELECT activity_key, title, has_notes, device, indoor, source, pace_s_per_km, pace_s_per_100m, "
        "avg_power_w, planned_session_id, weekday, date, flags FROM activities"))}
    title, has_notes, device, indoor, source, pace, swim_pace, power, planned, weekday, day, flags = by_key["a-run-1"]
    assert title == LONG_TITLE[:60] and has_notes == 1 and device == "3400000002" and indoor == 0
    assert source == "device" and pace == 294.0 and swim_pace is None
    assert power is None  # unmeasured is NULL, never 0
    assert planned == "s_qryrun0001"
    assert weekday == dt.date.fromisoformat(day).strftime("%a")
    assert by_key["a-swim-1"][3:5] == (1, "device") and by_key["a-swim-1"][6] == 120.0
    assert by_key["man_alice01"][3:5] == (None, "self_report")
    assert by_key["a-glitch-1"][-1] == "athlete_flagged"
    text = served_json(_ask(ALICE, "SELECT * FROM activities"))
    assert "private words" not in text  # notes are a flag, never text


def test_the_weighted_pace_recipe_counts_a_run_with_no_moving_time_on_its_duration():
    # A run with no moving time has a pace on its recorded duration (and moving_min NULL): the recipe the
    # dictionary gives must weigh it in, 10 km in 2,940 s and 5 km in 1,800 s being 316 s/km.
    alice = _seed_alice()
    with use_athlete(alice), open_session() as s:
        add_activity(s, _noon(7), sport=SportType.RUN, minutes=30, key="a-run-unmoved", distance_km=5.0)
    recipe = "sum(pace_s_per_km * distance_km) / sum(distance_km)"
    assert recipe in dict(dictionary.RULES)["weighted_pace"]
    assert _rows(ALICE, f"SELECT {recipe} FROM activities WHERE pace_s_per_km IS NOT NULL") == [[316.0]]


def test_laps_never_hold_pool_lengths():
    _seed_alice()
    assert _rows(ALICE, "SELECT activity_key, lap, duration_s, pace_s_per_km FROM laps ORDER BY activity_key, lap") == [
        ["a-run-1", 1, 1450, 290.0], ["a-run-1", 2, 1550, 310.0], ["a-swim-1", 1, 2400, 1200.0],
    ]
    assert _rows(ALICE, "SELECT length, idle, distance_m, stroke FROM swim_lengths ORDER BY length") == [
        [1, 0, 50.0, "freestyle"], [2, 0, 50.0, "freestyle"], [3, 1, None, None],
    ]


def test_zones_mark_one_primary_basis_per_activity():
    _seed_alice()
    rows = _rows(ALICE, "SELECT activity_key, basis, is_primary, zone, time_min FROM zones ORDER BY 1, 2, 4")
    ride = [r for r in rows if r[0] == "a-ride-1"]
    assert {(r[1], r[2]) for r in ride} == {("hr", 0), ("power", 1)}
    primary = "SELECT sum(time_min) FROM zones WHERE activity_key = 'a-ride-1' AND is_primary = 1"
    assert _rows(ALICE, primary) == [[60.0]]


def test_fitness_is_one_row_per_day_with_the_load_curve():
    alice = _seed_alice()
    with use_athlete(alice):
        today = athlete_today()
    first = _noon(5).date()
    assert _rows(ALICE, "SELECT count(*), count(DISTINCT date), min(date), max(date), sum(load), sum(bike_load) "
                        "FROM fitness") == [[(today - first).days + 1] * 2 + [first.isoformat(), today.isoformat(),
                                                                                220.0, 120.0]]
    assert _rows(ALICE, "SELECT ctl FROM fitness ORDER BY date LIMIT 1") == [[None]]  # the warm-up


def test_wellness_rows_are_mornings_whose_night_is_the_day_before():
    _seed_alice()
    rows = _rows(ALICE, "SELECT morning_date, night_of, resting_hr_bpm, overnight_hrv_ms, stress_score, missing "
                        "FROM wellness ORDER BY morning_date")
    assert len(rows) == 3
    for morning, night, *_ in rows:
        assert dt.date.fromisoformat(night) == dt.date.fromisoformat(morning) - dt.timedelta(days=1)
    (_, _, hr0, hrv0, _, _), (_, _, hr1, _, _, missing1), (_, _, hr2, _, stress2, missing2) = rows
    assert (hr0, hrv0) == (48.0, 61.0)
    assert hr1 is None and "resting_hr_bpm:missing_device_not_worn" in missing1
    assert hr2 == 47.0 and stress2 is None and "stress_score:day_in_progress" in missing2
    assert _rows(ALICE, "SELECT count(*) FROM wellness WHERE night_of <> date(morning_date, '-1 day')") == [[0]]


def test_days_name_their_weekdays_and_today():
    _seed_alice()
    rows = _rows(ALICE, "SELECT date, weekday, week_start, is_today, is_future FROM days")
    assert sum(r[3] for r in rows) == 1
    for day, weekday, week_start, _today, _future in rows:
        d = dt.date.fromisoformat(day)
        assert weekday == d.strftime("%a") and week_start == monday_of(d).isoformat()
    assert _rows(ALICE, "SELECT count(*) FROM days WHERE is_future = 1") == [[28]]


def test_planned_sessions_carry_their_status():
    _seed_alice()
    assert _rows(ALICE, "SELECT session_id, status, intent, planned_min FROM planned_sessions ORDER BY date") == [
        ["s_qryrun0001", "done", "easy", 50.0], ["s_qrylate001", "planned", "easy", 40.0],
    ]


def test_thresholds_are_the_pipelines_periods():
    alice = _seed_alice()
    with use_athlete(alice):
        newer = athlete_today() - dt.timedelta(days=15)
    rows = _rows(ALICE, "SELECT anchor, value, valid_from, valid_to FROM thresholds WHERE anchor = 'ftp' "
                        "ORDER BY valid_from")
    assert rows[-1] == ["ftp", 270.0, newer.isoformat(), None]
    assert rows[-2][:2] == ["ftp", 250.0] and rows[-2][3] == (newer - dt.timedelta(days=1)).isoformat()


def test_a_threshold_replaced_on_its_first_day_gets_no_period():
    # On the 1st the month-start sample and today's share a day: a state that held only between
    # them must not leave a one-day period beside its successor's.
    days = [dt.date(2026, 11, 1), dt.date(2026, 12, 1), dt.date(2026, 12, 1)]
    held = (250.0, "W", None, "selected", "declared", dt.date(2026, 10, 1))
    passing = (260.0, "W", None, "selected", "declared", dt.date(2026, 10, 20))
    newest = (270.0, "W", None, "selected", "declared", dt.date(2026, 12, 1))
    assert snapshot._periods(days, {0: held, 1: passing, 2: newest}) == [
        (held, dt.date(2026, 11, 1), dt.date(2026, 11, 30)), (newest, dt.date(2026, 12, 1), None),
    ]


def test_a_threshold_whose_evidence_falls_on_a_sample_day_starts_on_it():
    # A month-start sample reads the state as the day before ended, so a test on the 1st is first seen by a
    # later sample (here today's, mid-month): its period still starts on the 1st, not on the later sample.
    days = [dt.date(2026, 11, 1), dt.date(2026, 12, 1), dt.date(2026, 12, 15)]
    held = (250.0, "W", None, "selected", "declared", dt.date(2026, 10, 1))
    tested = (270.0, "W", None, "selected", "declared", dt.date(2026, 12, 1))
    assert snapshot._periods(days, {0: held, 1: held, 2: tested}) == [
        (held, dt.date(2026, 11, 1), dt.date(2026, 11, 30)), (tested, dt.date(2026, 12, 1), None),
    ]


def test_a_state_the_previous_sample_stated_keeps_its_period_when_the_next_starts_on_that_day():
    # The Dec 1 sample states a stale value first seen there; a test dated Dec 1 is first seen on Dec 15.
    # Back-dating the test to Dec 1 would end the stale state before it began, and the stated row vanished.
    days = [dt.date(2026, 10, 1), dt.date(2026, 11, 1), dt.date(2026, 12, 1), dt.date(2026, 12, 15)]
    current = (250.0, "W", None, "selected", "declared", dt.date(2026, 9, 1))
    stale = (250.0, "W", None, "stale", "declared", dt.date(2026, 9, 1))
    tested = (270.0, "W", None, "selected", "declared", dt.date(2026, 12, 1))
    assert snapshot._periods(days, {0: current, 1: current, 2: stale, 3: tested}) == [
        (current, dt.date(2026, 10, 1), dt.date(2026, 11, 30)),
        (stale, dt.date(2026, 12, 1), dt.date(2026, 12, 14)),
        (tested, dt.date(2026, 12, 15), None),
    ]


def test_the_note_names_the_last_sync_that_did_not_fail():
    alice = _seed_alice()
    now = dt.datetime.now(dt.UTC)
    with use_athlete(alice), open_session() as s:
        s.add(SyncRun(window_start=now.date(), window_end=now.date(), status="ok",
                      completed_at=now - dt.timedelta(days=2)))
        s.add(SyncRun(window_start=now.date(), window_end=now.date(), status="failed",
                      completed_at=now - dt.timedelta(hours=1)))
    with use_athlete(alice):
        zone = athlete_zone()
    note = _ask(ALICE, "SELECT count(*) FROM days")["note"]
    assert f"last sync {athlete_local(now - dt.timedelta(days=2), zone):%Y-%m-%d %H:%M}" in note


def test_peak_efforts_are_the_duration_curves_leaving_out_a_flagged_recording_and_a_runs_power():
    _seed_alice()
    assert _rows(ALICE, "SELECT activity_key, duration_s, power_w FROM peak_efforts ORDER BY duration_s") == [
        ["a-ride-1", 300, 280.0], ["a-ride-1", 1200, 250.0],
    ]


def test_peak_efforts_keep_exactly_the_efforts_the_duration_curve_counts():
    """The snapshot's filter is Python, the curve's SQL (``duration_curve._efforts``, its world-record check
    ``check_pace``): over an effort of each kind each rule leaves out, they keep the same efforts."""
    athlete = provision_user(ALICE)
    with use_athlete(athlete), open_session() as s:
        ride = add_activity(s, _noon(3), sport=SportType.BIKE, minutes=60, key="p-ride")
        spiked = add_activity(s, _noon(4), sport=SportType.BIKE, minutes=60, key="p-spikes", anomalies=["power_spikes"])
        flagged = add_activity(s, _noon(5), sport=SportType.BIKE, minutes=60, key="p-flagged",
                               anomalies=["athlete_flagged"])
        run = add_activity(s, _noon(6), sport=SportType.RUN, minutes=40, key="p-run", max_speed_ms=5.0)
        jumped = add_activity(s, _noon(7), sport=SportType.RUN, minutes=40, key="p-gps-jump", max_speed_ms=12.0)
        unmeasured = add_activity(s, _noon(8), sport=SportType.RUN, minutes=40, key="p-no-speed")
        for activity, sport, kind, seconds, metres, value in (
            (ride, SportType.BIKE, "power", 300, None, 280.0), (ride, SportType.BIKE, "power", 1200, None, 250.0),
            (spiked, SportType.BIKE, "power", 300, None, 900.0), (flagged, SportType.BIKE, "power", 300, None, 600.0),
            (run, SportType.RUN, "pace", None, 1000.0, 230.0), (run, SportType.RUN, "pace", None, 5000.0, 1250.0),
            (run, SportType.RUN, "pace", None, 400.0, 30.0),  # faster than the world record
            (run, SportType.RUN, "power", 300, None, 330.0), (ride, SportType.BIKE, "pace", None, 1000.0, 90.0),
            (jumped, SportType.RUN, "pace", None, 1000.0, 200.0),
            (unmeasured, SportType.RUN, "pace", None, 1000.0, 240.0),
        ):
            s.add(PeakEffort(activity_result_id=activity.id, sport_type=sport, effort_type=kind,
                             duration_seconds=seconds, distance_meters=metres, value=value,
                             recorded_at=activity.started_at))
        keys = {a.id: key for a, key in ((ride, "p-ride"), (run, "p-run"), (unmeasured, "p-no-speed"),
                                         (spiked, "p-spikes"), (flagged, "p-flagged"), (jumped, "p-gps-jump"))}
    with use_athlete(athlete), open_session() as s:
        curve = {
            (keys[row.activity_result_id], "power" if sport == "bike" else "pace", row.value)
            for sport in ("bike", "run") for row in s.execute(duration_curve._efforts(sport))
            if not row.artefact
            and (sport == "bike" or check_pace("run", row.distance_meters, row.value) is not SanityVerdict.IMPOSSIBLE)
        }
    kept = {tuple(r) for r in _rows(ALICE, "SELECT activity_key, kind, coalesce(power_w, time_s) FROM peak_efforts")}
    assert kept == curve == {("p-ride", "power", 280.0), ("p-ride", "power", 250.0), ("p-run", "pace", 230.0),
                             ("p-run", "pace", 1250.0), ("p-no-speed", "pace", 240.0)}


def test_weekly_by_sport_has_a_row_for_every_week_and_sport():
    _seed_alice()
    weeks = _rows(ALICE, "SELECT count(DISTINCT week_start) FROM days WHERE is_future = 0")[0][0]
    assert _rows(ALICE, "SELECT count(*) FROM weekly_by_sport") == [[weeks * 5]]
    (sessions, minutes), = _rows(ALICE, "SELECT sum(sessions), sum(duration_min) FROM weekly_by_sport")
    assert (sessions, minutes) == (5, 210)


def test_median_and_stdev_are_aggregates_and_window_functions():
    _seed_alice()
    assert _rows(ALICE, "SELECT median(distance_km), stdev(distance_km) FROM activities") == [
        [11.0, round(statistics.stdev([10.0, 2.0, 30.0, 12.0]), 6)],
    ]
    rows = _rows(ALICE, "SELECT median(load) OVER (ORDER BY date ROWS 1 PRECEDING) FROM activities ORDER BY date")
    assert len(rows) == 5


def test_the_data_dictionary_covers_exactly_the_snapshots_columns():
    alice = _seed_alice()
    _rows(ALICE, "SELECT 1")
    conn = sqlite3.connect(":memory:")
    conn.deserialize(snapshot._CACHE[alice].data)
    real = {
        (name, column[1])
        for (name,) in conn.execute("SELECT name FROM sqlite_master WHERE type IN ('table', 'view')")
        for column in conn.execute(f"PRAGMA table_info({name})")
    }
    answer = _ask(ALICE, "SELECT table_name, column_name FROM data_dictionary "
                         "WHERE table_name <> '*' AND column_name <> '*'", 2_000)
    # every row, not a first page (past 200 since WORKLOG D257)
    assert "More rows exist" not in answer["note"] and "cut at" not in answer["note"]
    described = {tuple(r) for r in answer["rows"]}
    assert described == real
    assert {r[0] for r in _rows(ALICE, "SELECT DISTINCT measured_by FROM data_dictionary "
                                       "WHERE column_name <> '*' AND table_name <> '*'")} <= set(dictionary.MEASURED_BY)


def test_a_row_naming_a_column_the_table_has_not_fails_the_build_in_words():
    conn = sqlite3.connect(":memory:")
    conn.executescript(schema.DDL)
    row = dict.fromkeys(dictionary.column_names("shoes"))
    row["shoe_name"] = row.pop("name")  # as many columns as the table, one misnamed
    with pytest.raises(KeyError, match=r"shoes: .*\['name', 'shoe_name'\]"):
        snapshot._insert(conn, "shoes", [row], frozenset())


# ── the lockdown ────────────────────────────────────────────────────────────


@pytest.fixture
def empty_snapshot() -> bytes:
    conn = sqlite3.connect(":memory:")
    conn.executescript(schema.DDL)
    conn.executemany("INSERT INTO days (date, weekday, iso_week, week_start, is_today, is_future) "
                     "VALUES (?, 'Mon', '2026-W01', '2025-12-29', 0, 0)", [(f"2026-01-{d:02d}",) for d in range(1, 31)])
    conn.commit()
    data = conn.serialize()
    conn.close()
    return data


def _refused(snapshot_bytes: bytes, sql: str) -> sqlite_run.QueryFailure:
    with pytest.raises(sqlite_run.QueryFailure) as failure:
        sqlite_run.run_query(snapshot_bytes, sql, 10)
    return failure.value


@pytest.mark.parametrize("sql", [
    "ATTACH DATABASE ':memory:' AS other",
    "DETACH DATABASE other",
    "PRAGMA table_info(days)",
    "CREATE TABLE t (x)",
    "INSERT INTO days (date) VALUES ('x')",
    "UPDATE days SET weekday = 'x'",
    "DELETE FROM days",
    "BEGIN",
    "SELECT 1; SELECT 2",
])
def test_a_statement_that_is_not_one_select_is_refused(empty_snapshot, sql):
    assert _refused(empty_snapshot, sql).code == "SQL_REFUSED"


@pytest.mark.parametrize("sql, named", [
    ("SELECT * FROM sqlite_master", "reading sqlite_master"),
    ("SELECT * FROM sqlite_schema", "reading sqlite_master"),
    ("SELECT * FROM pragma_table_info('days')", "reading pragma_table_info"),
    ("SELECT load_extension('x')", "load_extension()"),
    ("SELECT zeroblob(1000)", "zeroblob()"),
    ("SELECT randomblob(16)", "randomblob()"),
    ("SELECT json_extract('{}', '$.a')", "json_extract()"),
    ("WITH x AS (SELECT 1) INSERT INTO days (date) SELECT 1 FROM x", "INSERT"),
    ("WITH x AS (SELECT 1) DELETE FROM days", "DELETE"),
    ("WITH x AS (SELECT 1) UPDATE days SET weekday = 'x'", "UPDATE"),
])
def test_the_authorizer_refuses_what_a_select_reaches_for(empty_snapshot, sql, named):
    failure = _refused(empty_snapshot, sql)
    assert failure.code == "SQL_REFUSED" and named in failure.detail
    # A schema reader is told where the columns are; nobody else is.
    schema = named.startswith(("reading sqlite_", "reading pragma_"))
    assert ("columns are in data_dictionary" in failure.detail) == schema


@pytest.mark.parametrize("action, named", [
    (sqlite3.SQLITE_ATTACH, "ATTACH"), (sqlite3.SQLITE_DETACH, "DETACH"), (sqlite3.SQLITE_PRAGMA, "PRAGMA"),
    (sqlite3.SQLITE_CREATE_TABLE, "CREATE"), (sqlite3.SQLITE_CREATE_TEMP_VIEW, "CREATE"),
    (sqlite3.SQLITE_INSERT, "INSERT"), (sqlite3.SQLITE_UPDATE, "UPDATE"), (sqlite3.SQLITE_DELETE, "DELETE"),
    (sqlite3.SQLITE_TRANSACTION, "a transaction"), (sqlite3.SQLITE_DROP_TABLE, "DROP"),
])
def test_the_authorizer_denies_every_other_action(action, named):
    denied: list[str] = []
    assert sqlite_run.authorizer(set(), denied)(action, "days", None, "main", None) == sqlite3.SQLITE_DENY
    assert denied == [named]


def test_the_authorizer_allows_reads_of_the_snapshot_and_its_functions():
    read: set[str] = set()
    allow = sqlite_run.authorizer(read, [])
    assert allow(sqlite3.SQLITE_SELECT, None, None, None, None) == sqlite3.SQLITE_OK
    assert allow(sqlite3.SQLITE_READ, "laps", "duration_s", "main", None) == sqlite3.SQLITE_OK
    assert allow(sqlite3.SQLITE_FUNCTION, None, "median", None, None) == sqlite3.SQLITE_OK
    assert allow(sqlite3.SQLITE_READ, "laps", "x", "temp", None) == sqlite3.SQLITE_DENY
    assert read == {"laps"}


def test_a_runaway_recursion_and_a_huge_cross_join_are_stopped(empty_snapshot, monkeypatch):
    monkeypatch.setattr(sqlite_run, "QUERY_SECONDS", 0.3)
    assert _refused(empty_snapshot, "WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n) "
                                    "SELECT count(*) FROM n").code == "SQL_TIMEOUT"
    assert _refused(empty_snapshot, "SELECT count(*) FROM days a, days b, days c, days d, days e, days f"
                    ).code == "SQL_TIMEOUT"


_HEAP_PROBE = """
import sqlite3, sys
from traen.analytics.training_query import sqlite_run
sqlite_run.HEAP_LIMIT_BYTES = 32 * 1024 * 1024
try:
    db = sqlite3.connect(":memory:")
    db.execute("CREATE TABLE t (x)")
    sqlite_run.run_query(db.serialize(), sys.argv[1], 10)
    print("ran")
except sqlite_run.QueryFailure as failure:
    print(failure.code)
"""


def test_memory_is_bounded(empty_snapshot):
    # SQLite's heap limit is process-wide and can only be lowered, so the small one runs in a
    # process of its own and never reaches the tests after it.
    probe = subprocess.run(
        [sys.executable, "-c", _HEAP_PROBE,
         "WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n WHERE i < 3000000) "
         "SELECT count(*) FROM (SELECT DISTINCT printf('%050d', i) FROM n)"],
        capture_output=True, text=True, timeout=120, check=True,
    )
    assert probe.stdout.strip() == "SQL_MEMORY"
    assert _refused(empty_snapshot, (
        "WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n WHERE i < 200000) "
        "SELECT length(group_concat(printf('%020d', i))) FROM n")).code == "SQL_MEMORY"


def test_no_value_and_no_fetch_outgrows_an_answer(empty_snapshot):
    # A value longer than an answer can carry is refused; wide rows stop being fetched once they
    # pass the answer's size, so Python never holds 2,000 of them.
    assert _refused(empty_snapshot, "SELECT replace(printf('%.*c', 40000, 'x'), 'x', 'xx')").code == "SQL_MEMORY"
    wide = sqlite_run.run_query(empty_snapshot, "WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n "
                                "WHERE i < 400) SELECT printf('%.*c', 30000, 'x'), printf('%.*c', 30000, 'y') "
                                "FROM n", 2_000, 40_000)
    assert not wide.more and len(wide.rows) == 1
    too_wide = ", ".join(f"{i} AS c{i}" for i in range(sqlite_run.MAX_COLUMNS + 1))
    assert _refused(empty_snapshot, f"SELECT {too_wide}").code == "SQL_ERROR"


def test_the_deadline_reaches_inside_median_and_stdev(empty_snapshot, monkeypatch):
    # The progress handler never runs inside a Python aggregate, so each checks the clock itself.
    monkeypatch.setattr(sqlite_run, "QUERY_SECONDS", 0.3)
    started = time.monotonic()
    failure = _refused(empty_snapshot, (
        "WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n WHERE i < 99000) "
        "SELECT max(s) FROM (SELECT stdev(i) OVER (ORDER BY i ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED "
        "FOLLOWING) AS s FROM n)"))
    assert failure.code == "SQL_TIMEOUT" and time.monotonic() - started < 2.0


def test_a_query_runs_in_a_process_of_its_own_killed_at_the_wall_clock(empty_snapshot, monkeypatch):
    # The kill reaches what no progress handler does: here a long recursion, cut at 0.5 s.
    monkeypatch.setattr(sqlite_run, "PROCESS_SECONDS", 0.5)
    started = time.monotonic()
    with pytest.raises(sqlite_run.QueryFailure) as failure:
        sqlite_run.run_isolated(empty_snapshot, "WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n) "
                                                "SELECT count(*) FROM n", 10)
    assert failure.value.code == "SQL_TIMEOUT" and time.monotonic() - started < 2.0


def test_a_hostile_prepare_is_stopped_with_its_process(empty_snapshot):
    # Seventeen CTEs each joining the one before twice: SQLite spent ~29 s of CPU preparing it in the
    # app's own process before the query had its own process.
    ctes = ", ".join(["c0(x) AS (SELECT 1)"] + [f"c{i}(x) AS (SELECT p.x FROM c{i - 1} p, c{i - 1} q)"
                                                for i in range(1, 18)])
    started = time.monotonic()
    with pytest.raises(sqlite_run.QueryFailure) as failure:
        sqlite_run.run_isolated(empty_snapshot, f"WITH {ctes} SELECT count(*) FROM c17", 10)
    assert failure.value.code in ("SQL_MEMORY", "SQL_TIMEOUT")
    assert time.monotonic() - started < sqlite_run.PROCESS_SECONDS + 1


@pytest.mark.parametrize("returncode, code", [
    (1, "SQL_ERROR"),
    *[(-getattr(signal, name), code) for name, code in (("SIGKILL", "SQL_MEMORY"), ("SIGXCPU", "SQL_TIMEOUT"))
      if hasattr(signal, name)],
])
def test_a_query_process_that_dies_without_an_answer_is_named_by_its_exit(empty_snapshot, monkeypatch, returncode,
                                                                            code):
    # A traceback on stderr can quote the query: the log keeps the exit status alone.
    def died(command, **_kwargs):
        return subprocess.CompletedProcess(command, returncode, stdout=b"", stderr=b"SELECT 'my private words'")

    monkeypatch.setattr(sqlite_run.subprocess, "run", died)
    with capture_logs() as logs, pytest.raises(sqlite_run.QueryFailure) as failure:
        sqlite_run.run_isolated(empty_snapshot, "SELECT 'my private words'", 10)
    assert failure.value.code == code
    assert [e["returncode"] for e in logs if e["event"] == "training_query.process_failed"] == [returncode]
    assert "private" not in repr(logs)


_MEMORY_ERROR_PROBE = """
from traen.analytics.training_query import sqlite_run

def short_of_memory(*_args):
    raise MemoryError

sqlite_run.run_query = short_of_memory
sqlite_run._child()
"""


def test_a_memory_error_anywhere_in_the_query_process_answers_sql_memory(empty_snapshot):
    header = json.dumps({"sql": "SELECT 1", "max_rows": 10, "max_chars": None}).encode() + b"\n"
    done = subprocess.run([sys.executable, "-c", _MEMORY_ERROR_PROBE], input=header + empty_snapshot,
                          capture_output=True, timeout=60, check=True)
    assert json.loads(done.stdout)["code"] == "SQL_MEMORY"


def test_the_query_process_gets_the_snapshot_and_no_secret(empty_snapshot, monkeypatch):
    monkeypatch.setenv("TRAEN_DATABASE_URL", "postgresql://not-for-the-query")
    seen: dict = {}
    real = subprocess.run

    def spy(*args, **kwargs):
        seen.update(kwargs)
        return real(*args, **kwargs)

    monkeypatch.setattr(sqlite_run.subprocess, "run", spy)
    rows = sqlite_run.run_isolated(empty_snapshot, "SELECT count(*), median(is_today) FROM days", 10)
    assert rows.rows == [[30, 0.0]] and rows.read == frozenset({"days"})
    assert "TRAEN_DATABASE_URL" not in seen["env"] and set(seen["env"]) <= set(sqlite_run._CHILD_ENV)


def test_a_table_only_counted_is_not_listed_as_read(empty_snapshot):
    # Found on the production read-back (12-02): the authorizer sees columns, so the logged tables of
    # a bare count(*) are empty; whoever counts the tables a query used reads this first.
    assert sqlite_run.run_isolated(empty_snapshot, "SELECT count(*) FROM days", 10).read == frozenset()
    assert sqlite_run.run_isolated(empty_snapshot, "SELECT count(*) FROM days WHERE is_today = 0", 10).read == {"days"}


def test_a_statement_of_wide_characters_within_the_limit_runs(empty_snapshot):
    sql = "SELECT '" + "ø" * 9_000 + "' AS x"
    assert sqlite_run.run_query(empty_snapshot, sql, 1).rows == [["ø" * 9_000]]


def test_median_and_stdev_refuse_past_their_cap(empty_snapshot, monkeypatch):
    monkeypatch.setattr(sqlite_run, "MAX_AGGREGATE_VALUES", 10)
    for name in ("median", "stdev"):
        failure = _refused(empty_snapshot, f"SELECT {name}(is_today) FROM days")
        assert failure.code == "SQL_REFUSED" and f"{name}() takes at most 10 values" in failure.detail
    assert sqlite_run.run_query(empty_snapshot, "SELECT median(is_today) FROM days WHERE date < '2026-01-05'",
                                1).rows == [[0.0]]


def test_a_statement_longer_than_the_limit_is_refused(empty_snapshot):
    assert _refused(empty_snapshot, "SELECT 1 " + " " * 10_000).code == "SQL_REFUSED"


def test_clock_times_heart_rate_load_and_sleep_windows_are_typed_and_null_where_unknown():
    """WORKLOG D237: an activity's end is its start plus the longer of its timer's minutes and its elapsed time
    (the listing's, else the detail's: a run paused for 13 minutes ends 60 minutes after its start, not 47); a
    log given no clock time has neither (its stored noon is a placeholder: before D237 ``start_local`` printed
    it), and one given a clock time ends on its timer; ``hr_load`` is the stored
    heart-rate load, NULL where none is; a morning's sleep window is the night's, Garmin's start and end as the sync
    stored them. Each athlete reads only its own."""
    from tests.traen.wellness_fixtures import add_garmin_day

    _seed_alice()
    _seed_bob()
    alice = provision_user(ALICE)
    with use_athlete(alice), open_session() as s:
        zone = athlete_zone()
        today = athlete_today()
        run = add_activity(s, _noon(6), sport=SportType.RUN, minutes=47, key="a-run-2", hr_load_score=58.0,
                           load_score=55.0, raw_data={"duration": 2820.0},
                           raw_fields={"detail_data": {"summaryDTO": {"elapsedDuration": 3600.0}}})
        add_activity(s, _noon(6), sport=SportType.SWIM, minutes=30, key="man_alice02", provider="manual",
                     raw_data={"source": "dashboard", "start_time": "06:15"}, generated_by="manual")
        add_garmin_day(s, today - dt.timedelta(days=10), sleep_min=431.0, awake_min=37.0)
    rows = {r[0]: r[1:] for r in _rows(ALICE, (
        "SELECT activity_key, start_local, end_local, typeof(end_local), hr_load, typeof(hr_load) "
        "FROM activities"))}
    start = athlete_local(run.started_at, zone)
    assert rows["a-run-2"] == [start.strftime("%Y-%m-%d %H:%M"),
                               (start + dt.timedelta(minutes=60)).strftime("%Y-%m-%d %H:%M"), "text", 58.0, "real"]
    assert rows["a-ride-1"][3:] == [None, "null"]
    assert rows["man_alice01"][:2] == [None, None]  # no clock time given: no start, no end
    logged = dt.datetime.strptime(rows["man_alice02"][0], "%Y-%m-%d %H:%M")
    assert rows["man_alice02"][1] == (logged + dt.timedelta(minutes=30)).strftime("%Y-%m-%d %H:%M")
    woke = dt.datetime.combine(today - dt.timedelta(days=10), dt.time(5, 30), tzinfo=dt.UTC)
    assert _rows(ALICE, ("SELECT sleep_start_local, sleep_end_local, typeof(sleep_start_local) FROM wellness "
                         f"WHERE morning_date = '{(today - dt.timedelta(days=10)).isoformat()}'")) == [[
        athlete_local(woke - dt.timedelta(minutes=431 + 37), zone).strftime("%Y-%m-%d %H:%M"),
        athlete_local(woke, zone).strftime("%Y-%m-%d %H:%M"), "text"]]
    assert _rows(ALICE, "SELECT count(*) FROM wellness WHERE sleep_start_local IS NOT NULL") == [[1]]
    assert _rows(BOB, "SELECT count(*) FROM wellness WHERE sleep_start_local IS NOT NULL") == [[0]]
    assert _rows(BOB, "SELECT count(*) FROM activities WHERE hr_load IS NOT NULL") == [[0]]
