"""Tests for the dashboard assembler's readiness read. The Stats cards have their own modules
(``test_stats_*.py``)."""
from __future__ import annotations

from datetime import date, datetime, timedelta

from traen.db.session import get_engine, session_scope
from traen.pages.dashboard import build_today_payload


def _engine(p):
    e = get_engine()
    return e


def _seed_wellness(
    session, *, date_, hrv=None, rhr=None, sleep_min=None, sleep_score=None,
    stress=None, bb_high=None, bb_low=None,
):
    """Insert WellnessObservation rows for given metrics on date_."""
    from traen.db.models import (
        METRIC_ATTRIBUTES,
        WellnessMetric,
        WellnessObservation,
        WellnessStatus,
    )

    metrics_vals = {
        WellnessMetric.OVERNIGHT_HRV: hrv,
        WellnessMetric.RESTING_HR: rhr,
        WellnessMetric.SLEEP_DURATION: sleep_min,
        WellnessMetric.SLEEP_SCORE: sleep_score,
        WellnessMetric.STRESS_SCORE: stress,
        WellnessMetric.BODY_BATTERY_HIGH: bb_high,
        WellnessMetric.BODY_BATTERY_LOW: bb_low,
    }
    for metric, value in metrics_vals.items():
        if value is not None:
            unit, source_kind, evidence_tier = METRIC_ATTRIBUTES[metric]
            session.add(WellnessObservation(
                date=date_,
                metric=metric,
                status=WellnessStatus.OBSERVED,
                value=value,
                unit=unit,
                source_kind=source_kind,
                evidence_tier=evidence_tier,
                quality={},
                source_endpoint="test",
            ))


def test_readiness_none_on_empty_db(tmp_path):
    eng = _engine(tmp_path / "t.db")
    with session_scope(eng) as s:
        snap = build_today_payload(s, as_of=date(2026, 6, 15),
                                   generated_at=datetime(2026, 6, 15, 12, 0))
    assert snap.readiness is None


def test_readiness_present_when_seeded(tmp_path):
    eng = _engine(tmp_path / "t.db")
    anchor = date(2026, 6, 15)
    with session_scope(eng) as s:
        for i in range(20):
            _seed_wellness(s, date_=anchor - timedelta(days=i), hrv=48.0, rhr=52.0, sleep_min=430.0)
    with session_scope(eng) as s:
        snap = build_today_payload(s, as_of=anchor,
                                   generated_at=datetime(2026, 6, 15, 12, 0))
    assert snap.readiness is not None
    keys = {m.key for m in snap.readiness.metrics}
    assert {"hrv", "resting_hr", "sleep"} <= keys
