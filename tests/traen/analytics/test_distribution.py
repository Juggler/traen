"""Tests for traen.analytics.distribution — band math and the sync analytics function.

Port of:
  tests/agent/tools/training_composition/test_bands.py  (pure math, verbatim)
  tests/agent/tools/training_composition/test_get_training_distribution.py (select cases)

Pure-math tests use no DB; integration tests use a temp SQLite via session_scope.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

from tests.traen.activity_fixtures import add_activity
from tests.traen.candidate_fixtures import add_candidate
from traen.analytics import periods
from traen.analytics.distribution import (
    BIKE_BANDS,
    RUN_BANDS,
    DistributionResult,
    compute_band_breakpoints,
    format_pace_label,
    format_power_label,
    get_training_distribution,
    reband_histogram,
)
from traen.db.models import (
    ActivityResult,
    ActivitySplit,
    AnchorId,
    AnchorSport,
    ProtocolQuality,
    ThresholdAnchorCandidate,
)
from traen.db.session import get_engine, session_scope
from traen.enums import SportType

# ---------------------------------------------------------------------------
# DB helpers
# ---------------------------------------------------------------------------


def _seed_activity(
    session,
    *,
    sport: SportType,
    started_at: datetime,
    duration_minutes: int = 60,
    session_intent: dict | None = None,
    zone_distribution: dict | None = None,
    power_zone_distribution: dict | None = None,
    intensity_histogram: dict | None = None,
) -> ActivityResult:
    return add_activity(
        session, started_at, sport=sport, minutes=duration_minutes, provider="test", session_intent=session_intent,
        zone_distribution=zone_distribution, power_zone_distribution=power_zone_distribution,
        intensity_histogram=intensity_histogram,
    )


def _seed_threshold(
    session,
    *,
    anchor_sport: AnchorSport,
    anchor_id: AnchorId,
    value: float,
    unit: str,
    source_date: date | None = None,
) -> ThresholdAnchorCandidate:
    return add_candidate(session, anchor_sport, anchor_id, value, unit, source_date or date.today(),
                         derivation_method="test fixture", evidence_ref={"recorded_via": "test"},
                         evidence_summary="test fixture", protocol_quality=ProtocolQuality.ACCEPTABLE)


# ---------------------------------------------------------------------------
# Pure-math tests (ported verbatim from test_bands.py)
# ---------------------------------------------------------------------------


class TestComputeBandBreakpoints:
    def test_bike_ftp_280(self):
        """FTP=280W: breakpoints snap to nearest 5W."""
        breakpoints = compute_band_breakpoints(280, BIKE_BANDS, bin_width=5)
        assert breakpoints == [155, 180, 210, 245, 265, 295, 320, 365]

    def test_bike_ftp_250(self):
        """FTP=250W: breakpoints snap to nearest 5W."""
        breakpoints = compute_band_breakpoints(250, BIKE_BANDS, bin_width=5)
        assert breakpoints == [140, 165, 190, 220, 240, 265, 290, 325]

    def test_run_threshold_3_7(self):
        """Threshold speed 3.7 m/s: breakpoints snap to nearest 0.1."""
        breakpoints = compute_band_breakpoints(3.7, RUN_BANDS, bin_width=0.1)
        assert breakpoints == [2.6, 3.0, 3.3, 3.5, 3.7, 3.9, 4.3, 4.8]

    def test_breakpoints_are_strictly_increasing(self):
        """Even with small thresholds, breakpoints must be monotonically increasing."""
        breakpoints = compute_band_breakpoints(150, BIKE_BANDS, bin_width=5)
        for i in range(1, len(breakpoints)):
            assert breakpoints[i] > breakpoints[i - 1], (
                f"Breakpoint {i} ({breakpoints[i]}) not > {i - 1} ({breakpoints[i - 1]})"
            )


class TestRebandHistogram:
    def test_single_bin_maps_to_correct_band(self):
        """200W with FTP=280 is in the 65-75% band (180-210W)."""
        histogram_bins = {"200": 600}
        breakpoints = [155, 180, 210, 245, 265, 295, 320, 365]
        result = reband_histogram(histogram_bins, breakpoints, bin_width=5)
        assert result[2] == 600

    def test_below_first_breakpoint(self):
        """100W with breakpoints starting at 155W lands in band 0."""
        histogram_bins = {"100": 300}
        breakpoints = [155, 180, 210, 245, 265, 295, 320, 365]
        result = reband_histogram(histogram_bins, breakpoints, bin_width=5)
        assert result[0] == 300

    def test_above_last_breakpoint(self):
        """400W with breakpoints ending at 365W lands in the last band."""
        histogram_bins = {"400": 120}
        breakpoints = [155, 180, 210, 245, 265, 295, 320, 365]
        result = reband_histogram(histogram_bins, breakpoints, bin_width=5)
        assert result[len(breakpoints)] == 120

    def test_cap_bins_are_assigned(self):
        """Floor and ceiling cap bins get assigned correctly."""
        histogram_bins = {"<50": 60, ">600": 30, "200": 100}
        breakpoints = [155, 180, 210, 245, 265, 295, 320, 365]
        result = reband_histogram(histogram_bins, breakpoints, bin_width=5)
        assert result[0] == 60
        assert result[len(breakpoints)] == 30
        assert result[2] == 100

    def test_result_length_is_num_bands(self):
        """N breakpoints produce N+1 bands."""
        breakpoints = [155, 180, 210, 245, 265, 295, 320, 365]
        result = reband_histogram({}, breakpoints, bin_width=5)
        assert len(result) == len(breakpoints) + 1

    def test_empty_histogram_returns_zeros(self):
        breakpoints = [155, 180, 210]
        result = reband_histogram({}, breakpoints, bin_width=5)
        assert result == [0, 0, 0, 0]


class TestFormatPowerLabel:
    def test_first_band(self):
        assert format_power_label(0, [155, 180, 210]) == "<155W"

    def test_middle_band(self):
        assert format_power_label(1, [155, 180, 210]) == "155-180W"

    def test_last_band(self):
        assert format_power_label(3, [155, 180, 210]) == ">210W"


class TestFormatPaceLabel:
    def test_first_band_slowest(self):
        label = format_pace_label(0, [2.6, 3.0, 3.5], unit="km")
        assert label.startswith("slower than")

    def test_last_band_fastest(self):
        label = format_pace_label(3, [2.6, 3.0, 3.5], unit="km")
        assert label.startswith("faster than")

    def test_middle_band_has_range(self):
        label = format_pace_label(1, [2.6, 3.0, 3.5], unit="km")
        assert "/km" in label
        assert "-" in label


def test_a_period_label_and_window_read_by_week_and_by_month():
    """The bucketing ``distribution`` and ``benchmarks`` share (``traen/analytics/periods.py``)."""
    assert periods.period_label("2026-11-02", "week") == "W45 (Nov 2–Nov 8)"
    assert periods.period_label("2026-12-28", "week") == "W53 (Dec 28–Jan 3)"
    assert periods.period_label("2026-11-01", "month") == "Nov 2026"
    assert periods.compute_window(date(2026, 11, 4), 4, "week") == (date(2026, 10, 12), date(2026, 11, 8))
    assert periods.compute_window(date(2026, 2, 10), 3, "month") == (date(2025, 12, 1), date(2026, 2, 28))


# ---------------------------------------------------------------------------
# Integration tests — analytics function
# ---------------------------------------------------------------------------


def test_empty_db_returns_none(tmp_path):
    """get_training_distribution returns None when there are no activities."""
    engine = get_engine()
    with session_scope(engine) as session:
        result = get_training_distribution(session, sports=["run"], lookback=4, aggregation="week")
    assert result is None


def test_intent_distribution(tmp_path):
    """Intent counts are populated per sport."""
    engine = get_engine()
    now = datetime.now(UTC)
    with session_scope(engine) as session:
        _seed_activity(
            session, sport=SportType.BIKE, started_at=now - timedelta(days=3), session_intent={"primary": "tempo"}
        )
        _seed_activity(
            session, sport=SportType.BIKE, started_at=now - timedelta(days=1), session_intent={"primary": "vo2max"}
        )

    with session_scope(engine) as session:
        result = get_training_distribution(
            session,
            sports=["bike"],
            lookback=4,
            aggregation="week",
        )

    assert result is not None
    assert isinstance(result, DistributionResult)
    bike = result.sports_data["bike"]
    assert bike["n"] == 2
    assert bike["i_tempo"] == 1
    assert bike["i_vo2max"] == 1
    assert set(bike["intent_labels"]) == {"tempo", "vo2max"}


def test_zone_distribution(tmp_path):
    """HR and power zone totals are summed correctly."""
    engine = get_engine()
    now = datetime.now(UTC)
    with session_scope(engine) as session:
        _seed_activity(
            session,
            sport=SportType.BIKE,
            started_at=now - timedelta(days=2),
            zone_distribution={"Z1": 10.0, "Z2": 20.0, "Z3": 15.0},
            power_zone_distribution={"Z1": 8.0, "Z2": 18.0},
        )
        _seed_activity(
            session,
            sport=SportType.BIKE,
            started_at=now - timedelta(days=1),
            zone_distribution={"Z1": 5.0, "Z2": 10.0, "Z4": 5.0},
            power_zone_distribution={"Z1": 4.0, "Z2": 9.0},
        )

    with session_scope(engine) as session:
        result = get_training_distribution(
            session,
            sports=["bike"],
            lookback=4,
            aggregation="week",
        )

    assert result is not None
    bike = result.sports_data["bike"]
    assert bike["hr"]["Z1"] == 15.0
    assert bike["hr"]["Z2"] == 30.0
    assert bike["hr"]["Z3"] == 15.0
    assert bike["hr"]["Z4"] == 5.0
    assert bike["pwr"]["Z1"] == 12.0
    assert bike["pwr"]["Z2"] == 27.0

    # Period TSV should include hr_Z1 and pwr_Z1 columns
    lines = bike["periods"].strip().split("\n")
    headers = lines[0].split("\t")
    assert "hr_Z1" in headers
    assert "pwr_Z1" in headers


def test_bucket_distribution(tmp_path):
    """Bucket analysis (FTP-relative) works for bike when a threshold exists."""
    engine = get_engine()
    now = datetime.now(UTC)
    with session_scope(engine) as session:
        _seed_threshold(
            session,
            anchor_sport=AnchorSport.CYCLING,
            anchor_id=AnchorId.FTP,
            value=280.0,
            unit="W",
        )
        _seed_activity(
            session,
            sport=SportType.BIKE,
            started_at=now - timedelta(days=1),
            intensity_histogram={
                "metric": "power",
                "unit": "watts",
                "bin_width": 5,
                "bins": {"200": 1800, "205": 1200, "280": 600},
            },
        )

    with session_scope(engine) as session:
        result = get_training_distribution(
            session,
            sports=["bike"],
            lookback=4,
            aggregation="week",
        )

    assert result is not None
    bike = result.sports_data["bike"]
    assert bike["bucket_metric"] == "power"
    assert bike["bucket_threshold"] == 280.0
    # All 3600s = 60 min total
    assert sum(bike["bucket_total_min"]) == 60.0
    assert "bucket_labels" in bike

    # Period TSV keeps only non-zero columns (all-zero bands are dropped);
    # the bands carrying this fixture's minutes must be present.
    lines = bike["periods"].strip().split("\n")
    headers = lines[0].split("\t")
    assert any(h.startswith("b") and h[1:].isdigit() for h in headers)
    assert "thr" in headers


def test_weeks_window_respected(tmp_path):
    """Activities outside the lookback window are excluded."""
    engine = get_engine()
    now = datetime.now(UTC)
    with session_scope(engine) as session:
        # Recent activity (within 2 weeks)
        _seed_activity(
            session, sport=SportType.RUN, started_at=now - timedelta(days=3), session_intent={"primary": "easy"}
        )
        # Old activity (way outside window)
        _seed_activity(
            session, sport=SportType.RUN, started_at=now - timedelta(days=200), session_intent={"primary": "tempo"}
        )

    with session_scope(engine) as session:
        result = get_training_distribution(
            session,
            sports=["run"],
            lookback=2,
            aggregation="week",
        )

    assert result is not None
    # Only the recent activity should be included
    assert result.sports_data["run"]["n"] == 1
    assert result.sports_data["run"]["i_easy"] == 1
    # "tempo" from 200 days ago must not appear
    assert "i_tempo" not in result.sports_data["run"]


def test_swim_excluded_from_buckets(tmp_path):
    """Swim has no bucket analysis but intent/zones still work."""
    engine = get_engine()
    now = datetime.now(UTC)
    with session_scope(engine) as session:
        _seed_activity(
            session,
            sport=SportType.SWIM,
            started_at=now - timedelta(days=1),
            session_intent={"primary": "threshold"},
            zone_distribution={"Z1": 10.0, "Z2": 20.0},
        )

    with session_scope(engine) as session:
        result = get_training_distribution(
            session,
            sports=["swim"],
            lookback=4,
            aggregation="week",
        )

    assert result is not None
    swim = result.sports_data["swim"]
    assert "intent_labels" in swim
    assert "hr" in swim
    # No bucket keys for swim
    assert "bucket_metric" not in swim
    lines = swim["periods"].strip().split("\n")
    headers = lines[0].split("\t")
    assert "b0" not in headers


def test_no_threshold_produces_note(tmp_path):
    """When no threshold is on record, a note is added and buckets are omitted."""
    engine = get_engine()
    now = datetime.now(UTC)
    with session_scope(engine) as session:
        _seed_activity(
            session,
            sport=SportType.BIKE,
            started_at=now - timedelta(days=1),
            intensity_histogram={"metric": "power", "bin_width": 5, "bins": {"200": 600}},
        )

    with session_scope(engine) as session:
        result = get_training_distribution(
            session,
            sports=["bike"],
            lookback=4,
            aggregation="week",
        )

    assert result is not None
    assert "bucket_metric" not in result.sports_data["bike"]
    assert any("no threshold" in n for n in result.notes)


def test_multiple_sports(tmp_path):
    """Activities from run and bike are grouped into separate sport sections."""
    engine = get_engine()
    now = datetime.now(UTC)
    with session_scope(engine) as session:
        for i in range(3):
            _seed_activity(session, sport=SportType.RUN, started_at=now - timedelta(days=i + 1))
        for i in range(2):
            _seed_activity(session, sport=SportType.BIKE, started_at=now - timedelta(days=i + 1))

    with session_scope(engine) as session:
        result = get_training_distribution(
            session,
            sports=["run", "bike"],
            lookback=4,
            aggregation="week",
        )

    assert result is not None
    assert "run" in result.sports_data
    assert "bike" in result.sports_data
    assert result.sports_data["run"]["n"] == 3
    assert result.sports_data["bike"]["n"] == 2
    assert "3 activities" in result.coverage or "5 activities" in result.coverage


def test_month_aggregation(tmp_path):
    """Month aggregation produces period labels like 'Jun 2026'."""
    engine = get_engine()
    now = datetime.now(UTC)
    with session_scope(engine) as session:
        for i in range(4):
            _seed_activity(session, sport=SportType.RUN, started_at=now - timedelta(days=i * 7))

    with session_scope(engine) as session:
        result = get_training_distribution(
            session,
            sports=["run"],
            lookback=3,
            aggregation="month",
        )

    assert result is not None
    # Period labels in TSV should contain month names
    run = result.sports_data["run"]
    lines = run["periods"].strip().split("\n")
    # First line = headers, data rows contain month labels
    data_rows = lines[1:]
    assert len(data_rows) >= 1
    # Month labels look like "Jun 2026"
    assert any(
        any(
            month in row
            for month in ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
        )
        for row in data_rows
    )


# ---------------------------------------------------------------------------
# Fix 1 — derived-candidate fallback and stale suppression
# ---------------------------------------------------------------------------


def _seed_threshold_workout_activity(
    session,
    *,
    started_at: datetime,
    avg_power: int = 250,
    num_splits: int = 3,
    duration_seconds_per_split: int = 600,
) -> ActivityResult:
    """Seed stable threshold intervals without formal test provenance."""
    act = add_activity(session, started_at, sport=SportType.BIKE, minutes=60, provider="test",
                       session_intent={"primary": "threshold"})
    for i in range(num_splits):
        session.add(
            ActivitySplit(
                activity_result_id=act.id,
                split_order=i,
                duration_seconds=duration_seconds_per_split,
                avg_power=avg_power,
                split_type="work",
            )
        )
    return act


def test_ordinary_threshold_workout_does_not_create_bucket_threshold(tmp_path):
    """Stable intervals are observations, not automatic FTP evidence."""
    engine = get_engine()
    now = datetime.now(UTC)
    with session_scope(engine) as session:
        # Seed a threshold workout activity with work splits (no stored candidates).
        _seed_threshold_workout_activity(
            session,
            started_at=now - timedelta(days=3),
            avg_power=250,
        )
        # Seed a second bike activity within the window for the distribution query.
        _seed_activity(
            session,
            sport=SportType.BIKE,
            started_at=now - timedelta(days=1),
            intensity_histogram={
                "metric": "power",
                "unit": "watts",
                "bin_width": 5,
                "bins": {"200": 1800, "250": 600},
            },
        )

    with session_scope(engine) as session:
        result = get_training_distribution(
            session,
            sports=["bike"],
            lookback=4,
            aggregation="week",
        )

    assert result is not None
    bike = result.sports_data.get("bike")
    assert bike is not None
    assert "bucket_metric" not in bike
    assert any("no threshold" in note for note in result.notes)


def test_stale_candidate_suppresses_buckets(tmp_path):
    """Fix 1b: a very stale stored candidate (200+ days) is suppressed by the pipeline.

    The full pipeline (select_anchor / get_threshold_state with
    include_stale_candidates=False) filters out stale/very_stale candidates,
    returning None → bucket analysis is omitted and a note is added.
    The old _select_anchor_value would still see it (no stale filtering) and
    produce bucket data — which is wrong.
    """
    engine = get_engine()
    now = datetime.now(UTC)
    with session_scope(engine) as session:
        # Seed only a very stale FTP candidate (200 days old; stale threshold is 168).
        add_candidate(session, AnchorSport.CYCLING, AnchorId.FTP, 280.0, "W", (now - timedelta(days=200)).date(),
                      derivation_method="test fixture", evidence_ref={"recorded_via": "test"},
                      evidence_summary="very old test", protocol_quality=ProtocolQuality.ACCEPTABLE)
        _seed_activity(
            session,
            sport=SportType.BIKE,
            started_at=now - timedelta(days=1),
            intensity_histogram={
                "metric": "power",
                "unit": "watts",
                "bin_width": 5,
                "bins": {"200": 1800},
            },
        )

    with session_scope(engine) as session:
        result = get_training_distribution(
            session,
            sports=["bike"],
            lookback=4,
            aggregation="week",
        )

    assert result is not None
    bike = result.sports_data.get("bike")
    assert bike is not None
    # Stale candidate suppressed → no bucket analysis.
    assert "bucket_metric" not in bike, "Expected bucket analysis to be omitted for very stale candidate"
    assert any("no threshold" in n for n in result.notes), f"Expected 'no threshold' note; got: {result.notes}"


def test_bucket_threshold_rounded_for_non_integer_ftp(tmp_path):
    """bucket_threshold is rounded to int when FTP is non-integer (e.g. 307.7 → 308).

    Regression test for the raw-float display bug where 307.696... appeared in
    the distribution output instead of the whole-number 308.
    """
    engine = get_engine()
    now = datetime.now(UTC)
    with session_scope(engine) as session:
        _seed_threshold(
            session,
            anchor_sport=AnchorSport.CYCLING,
            anchor_id=AnchorId.FTP,
            value=307.7,
            unit="W",
        )
        _seed_activity(
            session,
            sport=SportType.BIKE,
            started_at=now - timedelta(days=1),
            intensity_histogram={
                "metric": "power",
                "unit": "watts",
                "bin_width": 5,
                "bins": {"200": 1800, "305": 600},
            },
        )

    with session_scope(engine) as session:
        result = get_training_distribution(
            session,
            sports=["bike"],
            lookback=4,
            aggregation="week",
        )

    assert result is not None
    bike = result.sports_data["bike"]
    assert bike["bucket_metric"] == "power"
    # Non-integer FTP 307.7 must be stored as rounded integer 308, not the raw float.
    assert bike["bucket_threshold"] == 308
    assert isinstance(bike["bucket_threshold"], int)
