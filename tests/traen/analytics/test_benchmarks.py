"""Tests for `get_benchmarks`, the core under the ``benchmarks`` tool.

Each test seeds sessions and reads the result as the tool publishes it (`_benchmarks`).
Covers:
- Empty DB → a valid result with an empty rows list.
- Seeded ActivityResult rows → expected benchmark rows (intent, confidence tier).
- Sanity filter: impossible speed session excluded; sanity_messages note present.
- Sport: only the requested sport is returned.
- Key fields present.
- volume-only sessions excluded, noted.
- The lookback window respected.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

from tests.traen.activity_fixtures import add_activity
from tests.traen.candidate_fixtures import add_candidate
from traen.analytics.benchmarks import get_benchmarks
from traen.db.models import (
    AnchorId,
    AnchorSport,
    ProtocolQuality,
)
from traen.db.session import get_engine, open_session, session_scope
from traen.enums import SportType


def _benchmarks(sport: str, lookback_weeks: int = 12) -> dict:
    """The sport's benchmarks as the ``benchmarks`` tool publishes them."""
    with open_session() as session:
        return get_benchmarks(session, sport=sport, lookback_weeks=lookback_weeks).agent_view()


# ---------------------------------------------------------------------------
# DB helpers
# ---------------------------------------------------------------------------


def _seed_run_activities(
    *,
    count: int = 8,
    intent: str = "endurance",
    avg_pace: str = "5:40",
    avg_hr: int = 137,
    days_back_start: int = 2,
    days_back_step: int = 7,
    data_tier: str = "full",
    distance_km: float = 10.0,
    duration_minutes: int = 55,
):
    """Seed `count` run ActivityResult rows with the given parameters.

    Uses uuid4-based provider_activity_id to avoid UNIQUE constraint conflicts
    when called multiple times in the same test.
    """
    engine = get_engine()
    now = datetime.now(UTC)
    with session_scope(engine) as session:
        for i in range(count):
            add_activity(
                session, now - timedelta(days=days_back_start + i * days_back_step), minutes=duration_minutes,
                distance_km=distance_km, avg_hr=avg_hr, avg_pace=avg_pace, session_intent={"primary": intent},
                data_tier=data_tier,
            )


def _seed_bike_activities(
    *,
    count: int = 8,
    intent: str = "endurance",
    avg_power: int = 210,
    avg_hr: int = 138,
    days_back_start: int = 2,
    days_back_step: int = 7,
    intensity_histogram: dict | None = None,
):
    """Seed `count` bike ActivityResult rows."""
    engine = get_engine()
    now = datetime.now(UTC)
    with session_scope(engine) as session:
        for i in range(count):
            add_activity(
                session, now - timedelta(days=days_back_start + i * days_back_step), sport=SportType.BIKE,
                minutes=60, distance_km=40.0, avg_hr=avg_hr, avg_power=avg_power, session_intent={"primary": intent},
                intensity_histogram=intensity_histogram,
            )


def _seed_ftp_threshold(*, ftp_watts: float = 280.0) -> None:
    """A bike FTP candidate dated today, of acceptable quality."""
    engine = get_engine()
    with session_scope(engine) as session:
        add_candidate(session, AnchorSport.CYCLING, AnchorId.FTP, ftp_watts, "W", date.today(),
                      derivation_method="test fixture", evidence_ref={"recorded_via": "test"},
                      evidence_summary="test fixture", protocol_quality=ProtocolQuality.ACCEPTABLE)


# ---------------------------------------------------------------------------
# Empty DB / no data
# ---------------------------------------------------------------------------


def test_empty_db_json_valid_contract(tmp_path, monkeypatch):
    """Empty DB → a valid result with an empty rows list."""
    monkeypatch.chdir(tmp_path)

    data = _benchmarks("run")
    assert data["rows"] == []
    assert "sport" in data
    assert data["sport"] == "run"


# ---------------------------------------------------------------------------
# Seeded data → expected rows
# ---------------------------------------------------------------------------


def test_run_benchmark_rows_and_confidence(tmp_path, monkeypatch):
    """8 endurance + 5 threshold runs → correct intents, confidence tiers, pace values."""
    monkeypatch.chdir(tmp_path)

    _seed_run_activities(count=8, intent="endurance", avg_pace="5:40", avg_hr=137)
    _seed_run_activities(
        count=5,
        intent="threshold",
        avg_pace="4:20",
        avg_hr=165,
        days_back_start=4,
        days_back_step=7,
    )

    data = _benchmarks("run")

    assert data["sport"] == "run"
    assert data["sessions_analyzed"] == 13
    assert "window" in data
    assert "coverage" in data

    rows_by_intent = {r["intent"]: r for r in data["rows"]}
    assert "endurance" in rows_by_intent
    assert "threshold" in rows_by_intent

    endurance = rows_by_intent["endurance"]
    assert endurance["n"] == 8
    assert endurance["confidence"] == "sufficient"
    assert endurance["median_pace"] == "5:40"  # all sessions have same pace

    threshold = rows_by_intent["threshold"]
    assert threshold["n"] == 5
    assert threshold["confidence"] == "usable"
    assert threshold["median_pace"] == "4:20"


def test_bike_benchmark_power_columns(tmp_path, monkeypatch):
    """8 endurance + 4 threshold bike rides → power columns populated, pace columns absent."""
    monkeypatch.chdir(tmp_path)

    _seed_bike_activities(count=8, intent="endurance", avg_power=210, avg_hr=138)
    _seed_bike_activities(count=4, intent="threshold", avg_power=280, avg_hr=168, days_back_start=4)

    data = _benchmarks("bike")

    assert data["sport"] == "bike"
    rows_by_intent = {r["intent"]: r for r in data["rows"]}
    assert "endurance" in rows_by_intent

    endurance = rows_by_intent["endurance"]
    assert endurance["n"] == 8
    assert endurance["median_power_w"] == 210
    assert "median_pace" not in endurance  # bike has no pace; null fields are dropped
    assert endurance["confidence"] == "sufficient"

    threshold = rows_by_intent["threshold"]
    assert threshold["median_power_w"] == 280


# ---------------------------------------------------------------------------
# Sanity filter: impossible speed session excluded
# ---------------------------------------------------------------------------


def test_sanity_filter_excludes_impossible_speed(tmp_path, monkeypatch):
    """3 normal + 1 impossible run (10km in 10 min = 16.7 m/s) → sessions_analyzed==3.

    The impossible session must appear in sanity_messages.
    """
    monkeypatch.chdir(tmp_path)

    # Seed 3 plausible endurance runs
    _seed_run_activities(count=3, intent="endurance", avg_pace="5:40", avg_hr=137)

    # Seed 1 impossible run: 10km in 10 minutes = 16.7 m/s (ceiling is 12.5)
    engine = get_engine()
    now = datetime.now(UTC)
    with session_scope(engine) as session:
        add_activity(session, now - timedelta(days=6), minutes=10, key="impossible_run_bench", distance_km=10.0,
                     avg_pace="1:00", avg_hr=180, session_intent={"primary": "endurance"})

    data = _benchmarks("run")

    assert data["sessions_analyzed"] == 3, f"Expected 3, got {data['sessions_analyzed']}"
    assert "sanity_messages" in data
    assert len(data["sanity_messages"]) == 1
    assert "world-record" in data["sanity_messages"][0]


# ---------------------------------------------------------------------------
# Sport filter
# ---------------------------------------------------------------------------


def test_sport_filter_run_excludes_bike(tmp_path, monkeypatch):
    """sport=run returns only run rows even when bike sessions exist."""
    monkeypatch.chdir(tmp_path)

    _seed_run_activities(count=4, intent="endurance")
    _seed_bike_activities(count=4, intent="endurance")

    data = _benchmarks("run")

    assert data["sport"] == "run"
    assert data["sessions_analyzed"] == 4


def test_sport_filter_bike(tmp_path, monkeypatch):
    """sport=bike returns only bike rows."""
    monkeypatch.chdir(tmp_path)

    _seed_run_activities(count=4, intent="endurance")
    _seed_bike_activities(count=5, intent="endurance")

    data = _benchmarks("bike")

    assert data["sport"] == "bike"
    assert data["sessions_analyzed"] == 5


# ---------------------------------------------------------------------------
# Lookback window
# ---------------------------------------------------------------------------


def test_weeks_lookback_respected(tmp_path, monkeypatch):
    """3 runs within 4 weeks + 3 runs at 6 weeks ago → lookback_weeks=4 yields sessions_analyzed==3."""
    monkeypatch.chdir(tmp_path)

    # 3 runs in the last 4 weeks (28 days)
    _seed_run_activities(
        count=3,
        intent="endurance",
        days_back_start=2,
        days_back_step=8,
    )
    # 3 runs outside 4 weeks (42–56 days ago)
    _seed_run_activities(
        count=3,
        intent="endurance",
        days_back_start=42,
        days_back_step=7,
    )

    data = _benchmarks("run", 4)
    assert data["sessions_analyzed"] == 3


# ---------------------------------------------------------------------------
# volume-only sessions excluded
# ---------------------------------------------------------------------------


def test_volume_only_excluded_noted(tmp_path, monkeypatch):
    """3 full + 4 volume-only endurance runs → sessions_analyzed==3, notes mention volume-only."""
    monkeypatch.chdir(tmp_path)

    _seed_run_activities(count=3, intent="endurance", data_tier="full")
    _seed_run_activities(
        count=4,
        intent="endurance",
        data_tier="volume_only",
        days_back_start=5,
        days_back_step=7,
    )

    data = _benchmarks("run")

    assert data["sessions_analyzed"] == 3
    assert any("volume-only" in note for note in data.get("notes", []))


# ---------------------------------------------------------------------------
# Contract: the published keys
# ---------------------------------------------------------------------------


def test_json_always_valid_with_data(tmp_path, monkeypatch):
    """The result carries its required keys."""
    monkeypatch.chdir(tmp_path)

    _seed_run_activities(count=5, intent="threshold", avg_pace="4:20", avg_hr=165)

    data = _benchmarks("run")

    # Required top-level keys
    for key in ("sport", "lookback_weeks", "sessions_analyzed", "rows", "coverage"):
        assert key in data, f"Missing key: {key}"

    # Row has required fields
    assert len(data["rows"]) >= 1
    row = data["rows"][0]
    for key in ("intent", "structure_mix", "n", "confidence", "most_recent"):
        assert key in row, f"Row missing key: {key}"


# ---------------------------------------------------------------------------
# median_hr_bpm is None when all HR values are 0 (missing HR sentinel)
# ---------------------------------------------------------------------------


def test_benchmark_med_hr_is_none_when_all_hr_missing(tmp_path, monkeypatch):
    """Bike activities with avg_hr=0 (Garmin missing-HR sentinel) → median_hr_bpm is None.

    Without the fix, 0 passes the `m[2] is not None` guard and
    statistics.median([0, 0, ...]) == 0, so the row shows med_hr 0
    instead of None.
    """
    monkeypatch.chdir(tmp_path)

    # Mirror test_bike_benchmark_power_columns: seed FTP + 8 endurance rides,
    # but with avg_hr=0 to simulate missing HR data.
    _seed_ftp_threshold(ftp_watts=280.0)
    _seed_bike_activities(count=8, intent="threshold", avg_power=280, avg_hr=0)

    data = _benchmarks("bike")

    rows_by_intent = {r["intent"]: r for r in data["rows"]}
    assert "threshold" in rows_by_intent, f"Expected threshold row, got: {list(rows_by_intent)}"
    row = rows_by_intent["threshold"]
    assert "median_hr_bpm" not in row, (
        f"Expected median_hr_bpm to be dropped when all HR=0, got {row.get('median_hr_bpm')!r}"
    )


# ---------------------------------------------------------------------------
# Pace P25 vs P75 direction
# ---------------------------------------------------------------------------


def test_pace_p25_slower_than_p75(tmp_path, monkeypatch):
    """P25 pace is slower (more seconds) than P75 pace — consistent with power direction."""
    monkeypatch.chdir(tmp_path)

    # Seed 7 threshold runs with varied paces (spread from 4:10 to 4:40)
    paces = ["4:10", "4:15", "4:20", "4:25", "4:30", "4:35", "4:40"]
    engine = get_engine()
    now = datetime.now(UTC)
    with session_scope(engine) as session:
        for i, pace in enumerate(paces):
            add_activity(session, now - timedelta(days=2 + i * 7), minutes=40, key=f"pace_spread_{i}",
                         distance_km=10.0, avg_pace=pace, avg_hr=165, session_intent={"primary": "threshold"})

    data = _benchmarks("run", 20)

    rows_by_intent = {r["intent"]: r for r in data["rows"]}
    row = rows_by_intent["threshold"]

    def _pace_to_seconds(pace: str) -> int:
        parts = pace.split(":")
        return int(parts[0]) * 60 + int(parts[1])

    p25_secs = _pace_to_seconds(row["slow_q_pace"])
    p75_secs = _pace_to_seconds(row["fast_q_pace"])
    median_secs = _pace_to_seconds(row["median_pace"])

    # P25 = easier (slower = more seconds); P75 = harder (faster = fewer seconds)
    assert p25_secs > median_secs >= p75_secs, (
        f"P25 ({row['slow_q_pace']}) should be slower than median ({row['median_pace']}) "
        f"which should be >= P75 ({row['fast_q_pace']})"
    )
