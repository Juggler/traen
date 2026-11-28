"""The wellness hole reader — gap 8's seam for gap 11, built.

The sync has recorded a per-(day, metric) `WellnessStatus` reason for every
wellness hole since the vocabulary existed, and nothing read it back: a
six-day hole around one athlete's worst-ever recovery cluster could only be
served as "missing" while the store knew whether the device had been worn.
These tests drive the real entry point (`get_wellness_view`) against seeded
rows and assert three things the design hangs on:

- the report NAMES the recorded reason, per contiguous span, counted per
  metric per day — including `unknown_missing_reason` for a day the sync
  wrote nothing at all;
- it is derived from the coverage line's own missing-day list, so the two
  surfaces cannot disagree about which days are holes (gap 6's rule); and
- it is NON-OPTIONAL and served even when the window is clean, because a
  field that vanishes exactly when there is nothing to report leaves "no
  holes" and "nobody looked" indistinguishable (`test_null_is_served_not_
  omitted`'s defect, one payload over).
"""

from __future__ import annotations

import datetime as dt
import re

from traen.analytics.wellness_view import get_wellness_view
from traen.db.context import DEFAULT_ATHLETE_ID, use_athlete
from traen.db.models import (
    METRIC_ATTRIBUTES,
    WellnessMetric,
    WellnessObservation,
    WellnessStatus,
)
from traen.db.session import get_engine, session_scope

END = dt.date(2026, 8, 6)
DAYS = 14
METRICS = ["resting_hr", "sleep_score"]


def _row(day: dt.date, metric: WellnessMetric, *, status: WellnessStatus,
         value: float | None = None) -> WellnessObservation:
    unit, source_kind, evidence_tier = METRIC_ATTRIBUTES[metric]
    return WellnessObservation(
        date=day,
        metric=metric,
        value=value,
        unit=unit,
        status=status,
        source_kind=source_kind,
        evidence_tier=evidence_tier,
        quality={"confidence": "high" if status is WellnessStatus.OBSERVED else "low"},
        source_endpoint="test",
    )


def _seed_day(s, day: dt.date, *, status: WellnessStatus) -> None:
    for name in METRICS:
        metric = WellnessMetric(name)
        value = 50.0 if status is WellnessStatus.OBSERVED else None
        s.add(_row(day, metric, status=status, value=value))


def _view(seeder):
    engine = get_engine()
    try:
        with use_athlete(DEFAULT_ATHLETE_ID), session_scope(engine) as s:
            seeder(s)
        with use_athlete(DEFAULT_ATHLETE_ID), session_scope(engine) as s:
            return get_wellness_view(s, days=DAYS, metrics=METRICS, end_date=END)
    finally:
        engine.dispose()


def _window_days() -> list[dt.date]:
    start = END - dt.timedelta(days=DAYS - 1)
    return [start + dt.timedelta(days=i) for i in range(DAYS)]


class TestTheHoleIsNamed:
    def test_a_contiguous_hole_becomes_one_span_with_its_recorded_reason(self):
        """The live case in miniature: observed days around a device-not-worn
        run. One span, its days counted, its statuses counted per metric-day."""
        hole = _window_days()[5:11]  # six contiguous days

        def seed(s):
            for day in _window_days():
                if day in hole:
                    _seed_day(s, day, status=WellnessStatus.MISSING_DEVICE_NOT_WORN)
                else:
                    _seed_day(s, day, status=WellnessStatus.OBSERVED)

        result = _view(seed)
        report = result.unobserved
        assert report.days_unobserved == 6
        assert len(report.spans) == 1
        span = report.spans[0]
        assert (span.start, span.end, span.days) == (hole[0], hole[-1], 6)
        # 6 days x 2 requested metrics, every row carrying the recorded reason.
        assert span.statuses == {"missing_device_not_worn": 12}
        assert f"{hole[0]}..{hole[-1]}" in report.statement
        assert "missing_device_not_worn 12" in report.statement
        assert "6 of 14 days" in report.statement

    def test_a_day_with_no_rows_at_all_reads_unknown_missing_reason(self):
        """The sync wrote NOTHING — that is its own answer, not a bucket to
        fold into the others, and it must not vanish for having no row."""
        days = _window_days()

        def seed(s):
            for day in days[:-1]:
                _seed_day(s, day, status=WellnessStatus.OBSERVED)
            # days[-1]: no rows written at all.

        result = _view(seed)
        report = result.unobserved
        assert report.days_unobserved == 1
        assert report.spans[0].statuses == {"unknown_missing_reason": 2}
        assert "unknown_missing_reason 2" in report.statement

    def test_mixed_reasons_inside_one_span_are_both_counted(self):
        days = _window_days()

        def seed(s):
            for day in days[:-2]:
                _seed_day(s, day, status=WellnessStatus.OBSERVED)
            _seed_day(s, days[-2], status=WellnessStatus.MISSING_DEVICE_NOT_WORN)
            _seed_day(s, days[-1], status=WellnessStatus.MISSING_WORN_NO_SIGNAL)

        result = _view(seed)
        report = result.unobserved
        assert len(report.spans) == 1
        assert report.spans[0].statuses == {
            "missing_device_not_worn": 2,
            "missing_worn_no_signal": 2,
        }

    def test_two_separate_holes_are_two_spans(self):
        days = _window_days()

        def seed(s):
            for i, day in enumerate(days):
                if i in (3, 8):
                    _seed_day(s, day, status=WellnessStatus.MISSING_WORN_NO_SIGNAL)
                else:
                    _seed_day(s, day, status=WellnessStatus.OBSERVED)

        result = _view(seed)
        assert result.unobserved.days_unobserved == 2
        assert [s.days for s in result.unobserved.spans] == [1, 1]

    def test_a_day_with_one_observed_metric_is_not_a_hole(self):
        """The definition boundary, shared with coverage: a day counts as
        observed when ANY requested metric is."""
        days = _window_days()

        def seed(s):
            for day in days[:-1]:
                _seed_day(s, day, status=WellnessStatus.OBSERVED)
            s.add(_row(days[-1], WellnessMetric.RESTING_HR,
                       status=WellnessStatus.OBSERVED, value=50.0))
            s.add(_row(days[-1], WellnessMetric.SLEEP_SCORE,
                       status=WellnessStatus.MISSING_WORN_NO_SIGNAL))

        result = _view(seed)
        assert result.unobserved.days_unobserved == 0


class TestTheReportIsNonOptionalAndConsistent:
    def test_a_clean_window_still_serves_the_report_on_both_views(self):
        """The null-is-served pattern: absence of holes is stated, never
        omitted, on the compact form and the detail form alike."""
        def seed(s):
            for day in _window_days():
                _seed_day(s, day, status=WellnessStatus.OBSERVED)

        result = _view(seed)
        assert result.unobserved.days_unobserved == 0
        assert result.unobserved.spans == []
        assert "every day" in result.unobserved.statement

        compact = result.summary_view()
        assert compact["unobserved"] == result.unobserved.statement
        detail = result.agent_view()
        assert detail["unobserved"]["days_unobserved"] == 0
        assert detail["unobserved"]["statement"] == result.unobserved.statement

    def test_the_report_and_the_coverage_line_agree(self):
        """Two surfaces, one fact (gap 6's rule): the report is DERIVED from
        coverage's missing-day list, and this pins that they cannot drift."""
        days = _window_days()

        def seed(s):
            for i, day in enumerate(days):
                if i in (2, 3, 9):
                    _seed_day(s, day, status=WellnessStatus.MISSING_DEVICE_NOT_WORN)
                else:
                    _seed_day(s, day, status=WellnessStatus.OBSERVED)

        result = _view(seed)
        observed_days = int(re.match(r"(\d+)/", result.coverage).group(1))
        assert result.unobserved.days_unobserved == DAYS - observed_days

    def test_many_spans_truncate_the_statement_but_never_the_data(self):
        """A dead feed over a long window must not turn the compact view into
        a page — and must not lose a single span from the report itself."""
        days = _window_days()

        def seed(s):
            for i, day in enumerate(days):
                # Alternate: 7 one-day holes separated by observed days.
                if i % 2 == 0:
                    _seed_day(s, day, status=WellnessStatus.MISSING_VENDOR_GAP)
                else:
                    _seed_day(s, day, status=WellnessStatus.OBSERVED)

        result = _view(seed)
        report = result.unobserved
        assert len(report.spans) == 7          # the data is complete
        assert "+1 more span(s)" in report.statement  # the line is bounded
        assert report.statement.count("[") == 6


def test_a_metric_named_twice_is_read_once():
    """``wellness(metrics=["resting_hr", "sleep_score", "resting_hr"])`` reads resting HR once: named
    twice, it was processed twice, its window counted 28 nights of 14 and each hole reason twice
    (survey A-6)."""
    days = _window_days()

    def seed(s):
        for i, day in enumerate(days):
            _seed_day(s, day, status=WellnessStatus.MISSING_DEVICE_NOT_WORN if i == 3 else WellnessStatus.OBSERVED)

    engine = get_engine()
    try:
        with use_athlete(DEFAULT_ATHLETE_ID), session_scope(engine) as s:
            seed(s)
        with use_athlete(DEFAULT_ATHLETE_ID), session_scope(engine) as s:
            once = get_wellness_view(s, days=DAYS, metrics=METRICS, end_date=END)
            twice = get_wellness_view(s, days=DAYS, metrics=[*METRICS, METRICS[0]], end_date=END)
    finally:
        engine.dispose()
    assert twice.model_dump() == once.model_dump()
    assert next(iter(twice.summary.values()))["n"] == DAYS - 1
