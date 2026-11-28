from __future__ import annotations

from datetime import date, timedelta
from typing import get_args

from traen.analytics.wellness_view import HrvTrendState
from traen.db.models import (
    METRIC_ATTRIBUTES,
    WellnessMetric,
    WellnessObservation,
    WellnessStatus,
)
from traen.db.session import open_session
from traen.pages.dashboard import readiness as rd
from traen.schemas.dashboard import ReadinessMetric


def test_fmt_sleep():
    assert rd._fmt_sleep(430.0) == "7:10 h"
    assert rd._fmt_sleep(425.0) == "7:05 h"
    assert rd._fmt_sleep(60.0) == "1:00 h"


def test_summary_reports_wellness_only():
    normal = [ReadinessMetric(key="hrv", label="HRV", value="48 ms", flag="normal")]
    assert rd._summary(normal) == "No recovery signal needs attention."
    flagged = [ReadinessMetric(key="hrv", label="HRV", value="40 ms", flag="caution")]
    assert rd._summary(flagged) == "HRV is trending low; check sleep, symptoms, and session feel."


def test_a_stale_caution_is_not_counted_in_the_summary():
    """F38: a reading over two days old shows greyed with its date and no "Watch" chip
    (ReadinessPanel), so the summary under it does not count its caution either."""
    stale_hrv = ReadinessMetric(key="hrv", label="HRV", value="40 ms", flag="caution", stale=True)
    assert rd._summary([stale_hrv]) == "No recovery signal needs attention."
    stale_rhr = ReadinessMetric(key="resting_hr", label="Resting HR", value="58 bpm", flag="caution", stale=True)
    fresh_hrv = ReadinessMetric(key="hrv", label="HRV", value="40 ms", flag="caution")
    assert rd._summary([fresh_hrv, stale_rhr]) == "HRV is trending low; check sleep, symptoms, and session feel."


def _seed_wellness(session, *, date_, hrv=None, rhr=None, sleep_min=None):
    vals = {
        WellnessMetric.OVERNIGHT_HRV: hrv,
        WellnessMetric.RESTING_HR: rhr,
        WellnessMetric.SLEEP_DURATION: sleep_min,
    }
    for metric, value in vals.items():
        if value is not None:
            unit, source_kind, evidence_tier = METRIC_ATTRIBUTES[metric]
            session.add(WellnessObservation(
                date=date_, metric=metric, status=WellnessStatus.OBSERVED, value=value,
                unit=unit, source_kind=source_kind, evidence_tier=evidence_tier,
                quality={}, source_endpoint="test",
            ))


def test_build_readiness_picks_latest_wellness(tmp_path):
    as_of = date(2026, 6, 18)
    with open_session() as s:
        for i in range(20):
            d = as_of - timedelta(days=i)
            _seed_wellness(s, date_=d, hrv=48.0, rhr=52.0, sleep_min=430.0)
    with open_session() as s:
        out = rd.build_readiness(s, as_of=as_of)
    keys = {m.key: m for m in out.metrics}
    assert keys["hrv"].value == "48 ms" and keys["hrv"].stale is False and keys["hrv"].as_of == as_of
    assert keys["hrv"].label == "HRV trend" and keys["hrv"].sub == "not enough history"
    assert keys["resting_hr"].value == "52 bpm"
    assert keys["sleep"].value == "7:10 h"
    assert "form" not in keys
    assert out.as_of == as_of and out.summary


def test_build_readiness_stale_when_old(tmp_path):
    as_of = date(2026, 6, 18)
    with open_session() as s:
        for i in range(16):
            d = as_of - timedelta(days=5 + i)  # newest obs is 5 days old
            _seed_wellness(s, date_=d, hrv=48.0)
    with open_session() as s:
        out = rd.build_readiness(s, as_of=as_of)
    hrv = next(m for m in out.metrics if m.key == "hrv")
    assert hrv.stale is True and hrv.as_of == as_of - timedelta(days=5)


def test_the_hrv_card_has_a_line_for_every_trend_state_and_no_other():
    """The card's line under the HRV value, one per state the trend can be in. A reference
    with no spread is scored against the HRV floor (toolkit evaluation item 8), so the line
    for an unscorable reference went with its state."""
    assert set(rd.HRV_STATE_COPY) == set(get_args(HrvTrendState))


def test_a_flat_hrv_reference_reads_as_the_usual_range(tmp_path):
    """Forty identical nights: a reference with no spread, once "baseline unscorable", is
    scored against the HRV floor, and a night on it is the usual range."""
    as_of = date(2026, 6, 18)
    with open_session() as s:
        for i in range(40):
            _seed_wellness(s, date_=as_of - timedelta(days=i), hrv=48.0)
    with open_session() as s:
        out = rd.build_readiness(s, as_of=as_of)
    hrv = next(m for m in out.metrics if m.key == "hrv")
    assert (hrv.sub, hrv.flag) == ("within usual range", "normal")


def test_build_readiness_none_on_empty_db(tmp_path):
    with open_session() as s:
        assert rd.build_readiness(s, as_of=date(2026, 6, 18)) is None
