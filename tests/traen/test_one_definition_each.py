"""Each constant or helper that was defined twice or more has one definition now (WP27, C1-C23).

The values below are the ones every copy held before the merge, written out, so a later edit to
the one definition shows up here as a changed value rather than as a silent change of score. The
identity asserts say every former reader imports that one object.
"""

from __future__ import annotations

import datetime as dt

import pytest

from traen import clock_text, intensity_domains, intensity_resolver, rpe
from traen import timezone as tz
from traen.analytics import (
    activity_history,
    adherence,
    benchmarks,
    distribution,
    duration_curve,
    efficiency,
    execution_flags,
    periods,
    plan_measures,
    strength_execution,
    strength_progression,
    swim_report_gate,
    week,
    zones_view,
)
from traen.analytics import execution as analytics_execution
from traen.analytics import load as analytics_load
from traen.analytics.audit import anchors as audit_anchors
from traen.analytics.audit import common as audit_common
from traen.analytics.audit import constants as audit_constants
from traen.analytics.audit import dated as audit_dated
from traen.analytics.audit import distribution as audit_distribution
from traen.analytics.audit import recovery as audit_recovery
from traen.analytics.monotony import monotony_strain
from traen.analytics.overview import fixed_load, prepare, sections_training
from traen.analytics.overview import fmt as overview_fmt
from traen.analytics.prediction import scoring
from traen.analytics.prediction import tables as prediction_tables
from traen.analytics.prescription import analysis
from traen.analytics.response import expected
from traen.analytics.session_analysis import context as session_context
from traen.analytics.session_analysis import history as session_history
from traen.analytics.threshold_state import consistency, formatters, selector, status, view
from traen.analytics.threshold_state.models import AnchorId, SelectionStatus, StalenessBand
from traen.app import feedback_api
from traen.coach.items import checks
from traen.feedback import store as feedback_store
from traen.pages.dashboard import (
    _card,
    activity_detail,
    comparison,
    intensity,
    performance,
    plan_page,
    plan_view,
    profile,
    progress,
    stats_context,
    stats_plan,
    volume,
    wellness,
    years,
)
from traen.pages.dashboard import load as dashboard_load
from traen.plan import dates, drift, match_source, schema, session_read
from traen.schemas import execution
from traen.transformers import garmin, histogram, interval_detector, manual, session_parts, swim_report, title_generator

pytestmark = pytest.mark.fail_closed  # reaches the server (fail-closed-tests; tests/traen/conftest.py)


def test_the_values_are_the_ones_every_copy_held():
    assert efficiency.RPE_DELTA_BAND == 0.75
    assert status.SELECTED_STATUSES == frozenset({SelectionStatus.AUTHORITATIVE, SelectionStatus.PROVISIONAL})
    assert status.STALE_BANDS == frozenset({StalenessBand.STALE, StalenessBand.VERY_STALE})
    assert status.HR_MAX_ANCHORS == frozenset({AnchorId.HR_MAX_CYCLING, AnchorId.HR_MAX_RUNNING})
    assert dates.WEEKDAY_INDEX == {"mon": 0, "tue": 1, "wed": 2, "thu": 3, "fri": 4, "sat": 5, "sun": 6}
    assert dates.WEEKDAY_CODES == ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
    assert dates.WEEKDAY_NAMES == ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
    assert dates.WEEKDAY_ABBRS == ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
    assert audit_constants.LOOSE_INTENTS == ("recovery", "warmup", "cooldown", "technique")
    assert audit_constants.ENDURANCE_SPORTS == ("run", "bike", "swim")
    assert schema.ISO_WEEK_RE.pattern == r"^(\d{4})-W(\d{2})$"
    assert drift.TOMBSTONE_SUFFIX == "(removed)"
    assert _card.MEASURES == (("hours", "Hours"), ("km", "Km"), ("tss", "TSS"))
    assert _card.MEASURE_UNIT == {"hours": "h", "km": "km", "tss": "TSS"}
    assert feedback_store.KINDS == ("idea", "bug", "other")
    assert execution.EXECUTED_STATUSES == frozenset({"completed", "partial", "modified", "substituted"})
    assert audit_constants.FALLBACK_BUDGET == 0.15
    assert intensity_domains.SUB_ZONE_SUFFIXES == ("-low", "-mid", "-high")


def test_every_former_reader_uses_the_one_definition():
    assert execution_flags.RPE_DELTA_BAND is efficiency.RPE_DELTA_BAND
    for module in (progress, consistency, zones_view):
        assert module.SELECTED_STATUSES is status.SELECTED_STATUSES
    for module in (profile, zones_view):
        assert module.STALE_BANDS is status.STALE_BANDS
    assert selector.HR_MAX_ANCHORS is status.HR_MAX_ANCHORS
    assert match_source.WEEKDAY_INDEX is dates.WEEKDAY_INDEX
    assert audit_common.session_date is dates.session_date
    for module in (stats_plan, volume, stats_context, dashboard_load, performance, wellness, intensity, plan_view,
                   checks):
        assert module.monday_of is dates.monday_of
    for module in (session_read, plan_page, plan_measures, execution_flags):
        assert module.iso_weeks_between is dates.iso_weeks_between
    for module in (activity_history, session_history, session_context, zones_view):
        assert module.naive_utc is tz.naive_utc
    for module in (week, analytics_execution, plan_measures):
        assert module.activities_on_days is activity_history.activities_on_days
    assert distribution.compute_window is periods.compute_window
    assert distribution.period_label is periods.period_label
    for module in (title_generator, interval_detector, benchmarks, adherence, swim_report_gate, activity_detail,
                   progress, checks):
        assert module.clock_seconds is clock_text.clock_seconds
    for module in (view, formatters, swim_report, manual, benchmarks, swim_report_gate, activity_detail,
                   plan_view, profile, duration_curve, overview_fmt, plan_measures, title_generator):
        assert module.clock_text is clock_text.clock_text
    assert garmin.pace_per_km is session_parts.pace_per_km is clock_text.pace_per_km
    assert expected.zone_bands.__module__ == "traen.rpe"
    assert prepare.moving_seconds is fixed_load.moving_seconds
    assert analysis.LOOSE_INTENTS is audit_distribution.LOOSE_INTENTS is audit_constants.LOOSE_INTENTS
    assert audit_anchors.ENDURANCE_SPORTS is audit_distribution.ENDURANCE_SPORTS
    assert scoring.is_removal is drift.is_removal
    for module in (comparison, years):
        assert module.MEASURES is _card.MEASURES
        assert module.MEASURE_UNIT is _card.MEASURE_UNIT
    assert feedback_api.store.KINDS is feedback_store.KINDS
    assert plan_view.EXECUTED_STATUSES is dashboard_load.EXECUTED_STATUSES is execution.EXECUTED_STATUSES
    # WORKLOG item 21: the fallback budget, the endurance sports, monotony and strain, the bin key.
    for module in (audit_distribution, analysis, prediction_tables):
        assert module.FALLBACK_BUDGET is audit_constants.FALLBACK_BUDGET
    assert audit_dated.ENDURANCE_SPORTS is audit_constants.ENDURANCE_SPORTS
    for module in (audit_recovery, prepare, analytics_load):
        assert module.monotony_strain is monotony_strain
    for module in (fixed_load, sections_training):
        assert module.bin_value is histogram.bin_value
    for name in ("counted_sets", "volume_load", "top_set"):
        assert getattr(strength_execution, name) is getattr(strength_progression, name)
    assert rpe.open_bottom_bounds is intensity_resolver.open_bottom_bounds
    assert intensity_resolver.SUB_ZONE_SUFFIXES is intensity_domains.SUB_ZONE_SUFFIXES


def test_a_period_label_reads_as_both_callers_printed_it():
    """C7: ``benchmarks`` and ``distribution`` each had a ``_period_label``; one wrapped the month
    label in an f-string, which prints the same text. Both callers' labels, pinned."""
    assert periods.period_label("2026-11-02", "week") == "W45 (Nov 2–Nov 8)"
    assert periods.period_label("2026-12-28", "week") == "W53 (Dec 28–Jan 3)"
    assert periods.period_label("2026-11-01", "month") == "Nov 2026"
    assert periods.compute_window(dt.date(2026, 11, 4), 4, "week") == (dt.date(2026, 10, 12), dt.date(2026, 11, 8))
    assert periods.compute_window(dt.date(2026, 2, 10), 3, "month") == (dt.date(2025, 12, 1), dt.date(2026, 2, 28))


def test_a_histogram_bin_reads_as_both_overview_decoders_read_it():
    """D-14: the fixed yardstick's run load and the whole-history zones each decoded the writer's
    bin keys; one reading now, beside the writer. A run reader still skips the open bottom bin."""
    assert histogram.bin_value("200", 5) == 202.5
    assert histogram.bin_value("3.5", 0.1) == pytest.approx(3.55)
    assert histogram.bin_value(">600", 5) == 605.0
    assert histogram.bin_value(">6.5", 0.1) == pytest.approx(6.6)
    assert histogram.bin_value("<50", 5) == 25.0
    assert histogram.bin_value("n/a", 5) is None
