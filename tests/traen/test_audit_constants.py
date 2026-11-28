"""Audit doctrine constants + rollup maps — completeness and consistency."""

from __future__ import annotations

from tests.traen.plan_rows import parse_week_text
from traen.analytics.audit import constants
from traen.analytics.audit.constants import (
    DEFAULT_REFERENCE_FOR_SPORT,
    LONG_RUN_SPIKE_SEVERE,
    LONG_RUN_SPIKE_SMALL,
    METRIC_FOR_OF,
    MIN_BASELINE_WEEKLY_MINUTES,
    VO2_TYPES,
)
from traen.intensity_domains import DOMAIN_TABLE
from traen.plan.validation import (
    HARD_BY_SPORT,
    QUALITY_BY_SPORT,
    is_hard_session,
    is_quality_session,
)
from traen.zone_defaults import get_defaults

_SCHEMA_KEYS = [
    ("bike", "power"),
    ("bike", "heart_rate"),
    ("run", "heart_rate"),
    ("run", "pace"),
    ("swim", "pace"),
]


def test_the_domain_table_covers_every_default_zone_name():
    for key in _SCHEMA_KEYS:
        names = [z["name"] for z in get_defaults(*key)]
        assert set(names) == set(DOMAIN_TABLE[key]), key


def test_metric_for_of_targets_valid_schemas():
    assert set(METRIC_FOR_OF) == {"ftp", "lthr_bike", "lthr_run", "threshold_pace", "css"}
    for key in METRIC_FOR_OF.values():
        assert key in DOMAIN_TABLE
    for key in DEFAULT_REFERENCE_FOR_SPORT.values():
        assert key in DOMAIN_TABLE


def test_vo2_types_cover_endurance_sports():
    assert set(VO2_TYPES) == {"run", "bike", "swim"}


_HARD_RUN_WEEK = (
    "iso_week: 2026-W25\n"
    "sessions:\n"
    "  - id: s_hardrun001\n"
    "    day: tue\n"
    "    sport: run\n"
    "    title: Hills\n"
    "    purpose: lt2\n"
    "    prescription:\n"
    "      description: hill reps\n"
    "      general_info:\n"
    "        title: Hills\n"
    "        workout_type: hills\n"
    "        estimated_duration_minutes: 60\n"
    "        purpose: lt2\n"
    "        difficulty: 7\n"
    "      session_structure:\n"
    "        - type: segment\n"
    "          intent: work\n"
    "          name: main\n"
    "          prescription: {mode: time, time_minutes: 60}\n"
    "          targets: {intensity: {percent: 100.0, of: threshold_pace}}\n"
)


def test_public_hard_session_helpers():
    week = parse_week_text(_HARD_RUN_WEEK)
    assert is_hard_session(week.sessions[0]) is True
    assert is_quality_session(week.sessions[0]) is True  # hard work is quality work
    assert "threshold" in HARD_BY_SPORT["run"]
    assert HARD_BY_SPORT["strength"] == frozenset()
    assert QUALITY_BY_SPORT["strength"] == frozenset()
    assert set(QUALITY_BY_SPORT) == set(HARD_BY_SPORT)


def test_the_spike_thresholds_hold_the_numbers_their_comment_quotes():
    """The spike's thresholds were transcribed from a sports-science skill that no longer
    ships (D3, 2026-10-29), and their comment in ``traen/analytics/audit/constants.py``
    quotes the sentences they came from. Changing a number is a doctrine decision, made
    on purpose: change its quoted reason, and this test, with it."""
    assert (LONG_RUN_SPIKE_SMALL, LONG_RUN_SPIKE_SEVERE) == (1.10, 2.00)
    assert MIN_BASELINE_WEEKLY_MINUTES == 30.0
    assert constants.__doc__ is not None and "D3" in constants.__doc__
