"""Issue #227 — quality exposure, spacing classification, above-threshold share.

The audit used to answer all three questions from one hard/not-hard label, and a
week holding prescribed sweet-spot work came back as "zero hard sessions" — while
this repository's own cycling skill called sweet spot density-focused threshold
work and capped it at two per week.

The flags that once explained these counts (a per-sport quality cap, a sweet-spot
adjacency rule) were never served by the published audit and left in WP30 step 6;
the counts and the hard-session list they read are what these cases pin.

The third question is pinned by its own case. Sweet spot at 90 % FTP stays in the
MIDDLE zone domain: the fix must not have bought a quieter distribution section
by moving minutes into the high domain, which is a physiological claim this issue
did not establish.
"""

from __future__ import annotations

import pytest

from tests.traen.audit_yaml import endurance_session, week_before, week_yaml
from tests.traen.plan_rows import parse_week_text
from traen.analytics.audit.distribution import build_distribution_section
from traen.analytics.audit.recovery import build_recovery_section
from traen.analytics.audit.spacing import build_spacing_section
from traen.plan.validation import (
    HARD_BY_SPORT,
    QUALITY_BY_SPORT,
    is_hard_session,
    is_quality_session,
    session_intensity,
)

_ISO = "2026-W37"
_PROFILE = {"threshold_speed": 4.0, "ftp": 250.0, "css": 1.3}


def _bike(day, sid, *, workout_type, minutes=60, percent=65.0):
    return endurance_session(
        sport="bike", day=day, minutes=minutes, workout_type=workout_type, sid=sid, percent=percent,
    )


def _sweet_spot(day, sid, *, minutes=30):
    """A clearly authored sweet-spot ride: 88-94 % FTP per the served doctrine."""
    return _bike(day, sid, workout_type="sweet_spot", minutes=minutes, percent=90.0)


def _endurance(day, sid, *, minutes=90):
    return _bike(day, sid, workout_type="endurance", minutes=minutes, percent=65.0)


def _recovery(sessions):
    week = parse_week_text(week_yaml(_ISO, sessions))
    return build_recovery_section(week=week, daily_tss={}, training_days=())


def _distribution(sessions):
    week = parse_week_text(week_yaml(_ISO, sessions))
    return build_distribution_section(week=week, profile=_PROFILE, zone_sets={})


def _spacing(sessions):
    week = parse_week_text(week_yaml(_ISO, sessions))
    return build_spacing_section(week=week, prev_week=week_before(week))


# ─── The classifier itself ────────────────────────────────────────────────────


def test_the_three_classes_are_distinct_and_the_sets_do_not_overlap():
    for sport, quality in QUALITY_BY_SPORT.items():
        assert not (quality & HARD_BY_SPORT[sport]), sport
    # Sweet spot (issue #227) and, with their own citation, run and bike tempo (WORKLOG D255(a), E-S240).
    assert QUALITY_BY_SPORT["bike"] == frozenset({"sweet_spot", "tempo"})
    assert QUALITY_BY_SPORT["run"] == frozenset({"tempo"})
    assert QUALITY_BY_SPORT["swim"] == frozenset()

    week = parse_week_text(week_yaml(_ISO, [
        _sweet_spot("tue", "s_cls0000001"),
        _bike("thu", "s_cls0000002", workout_type="threshold", percent=100.0),
        _endurance("sun", "s_cls0000003"),
    ]))
    sweet, hard, easy = week.sessions
    assert session_intensity(sweet) == "quality"
    assert session_intensity(hard) == "hard"
    assert session_intensity(easy) == "easy"
    # Hard is a strict subset of quality: hard sessions are quality too.
    assert [is_hard_session(s) for s in week.sessions] == [False, True, False]
    assert [is_quality_session(s) for s in week.sessions] == [True, True, False]


# ─── Quality exposure ─────────────────────────────────────────────────────────


def test_issue_227_reproduction_is_no_longer_an_all_easy_week():
    """The issue's own probe: one 30-min sweet spot + two endurance rides."""
    sessions = [
        _sweet_spot("tue", "s_0000000001"),
        _endurance("mon", "s_000000000a"),
        _endurance("sun", "s_000000000b"),
    ]
    section = _recovery(sessions)

    assert section.quality_count_total == 1
    assert section.quality_count_by_sport == {"bike": 1}
    # The spacing-grade count is untouched — a sweet-spot ride is not hard.
    assert section.hard_count_total == 0
    assert section.hard_count_by_sport == {}
    # And the sweet-spot day is not counted as one of the week's easy days.
    assert section.easy_days == 2


def test_sweet_spot_only_week_is_quality_exposure_without_hard_spacing():
    sessions = [_sweet_spot("wed", "s_ss00000001", minutes=60), _endurance("sun", "s_ss00000002")]
    section = _recovery(sessions)
    spacing = _spacing(sessions)

    assert section.quality_count_total == 1 and section.hard_count_total == 0
    # It buys no 48 h shadow and appears in no hard-session list.
    assert spacing.hard_sessions == []


def test_a_run_tempo_is_quality_counted_and_never_spaced_as_hard():
    """WORKLOG D255(a) (E-S240): a tempo run, above a group VT1, is a quality stimulus. It counts in
    the recovery section's quality count and is absent from spacing's hard list: quality makes no
    spacing claim. A bike tempo likewise."""
    sessions = [
        endurance_session(sport="run", day="tue", minutes=50, workout_type="tempo", sid="s_tmp0000001", percent=88.0),
        _bike("thu", "s_tmp0000002", workout_type="tempo", percent=80.0),
        _endurance("sun", "s_tmp0000003"),
    ]
    section = _recovery(sessions)
    spacing = _spacing(sessions)

    assert section.quality_count_by_sport == {"run": 1, "bike": 1} and section.hard_count_total == 0
    assert spacing.hard_sessions == []
    assert [r.workout_type for r in spacing.quality_sessions] == ["tempo", "tempo"]


def test_threshold_work_is_hard_and_quality_at_once():
    sessions = [
        _bike("wed", "s_thr0000001", workout_type="threshold", percent=100.0),
        _endurance("sun", "s_thr0000002"),
    ]
    section = _recovery(sessions)

    assert section.hard_count_total == 1 and section.quality_count_total == 1
    assert section.hard_count_by_sport == section.quality_count_by_sport == {"bike": 1}


def test_vo2_work_is_hard_quality_and_counted_as_vo2():
    sessions = [
        _bike("wed", "s_vo20000001", workout_type="vo2max", percent=115.0),
        _endurance("sun", "s_vo20000002"),
    ]
    section = _recovery(sessions)

    assert section.hard_count_total == 1
    assert section.quality_count_total == 1
    assert section.vo2_count_total == 1


# ─── Frequency: the quality count ─────────────────────────────────────────────


def test_three_sweet_spot_sessions_count_as_three_quality_sessions():
    """The issue's second probe: three sweet-spot rides used to count as zero."""
    sessions = [
        _sweet_spot(day, f"s_ss3{i:07d}") for i, day in enumerate(("tue", "thu", "sat"))
    ] + [_endurance("sun", "s_ss30000099", minutes=180)]
    section = _recovery(sessions)

    assert section.quality_count_by_sport == {"bike": 3}
    assert section.hard_count_total == 0


def test_the_quality_count_holds_hard_and_sub_threshold_quality_together():
    sessions = [
        _bike("tue", "s_mix0000001", workout_type="threshold", percent=100.0),
        _bike("thu", "s_mix0000002", workout_type="vo2max", percent=115.0),
        _sweet_spot("sat", "s_mix0000003"),
    ]
    section = _recovery(sessions)
    assert section.quality_count_by_sport == {"bike": 3}
    assert section.hard_count_by_sport == {"bike": 2}


# ─── Spacing: sweet spot is not a hard session ────────────────────────────────


def test_sweet_spot_the_day_after_a_threshold_ride_is_not_a_hard_session():
    sessions = [
        _bike("tue", "s_adj0000001", workout_type="threshold", percent=100.0),
        _sweet_spot("wed", "s_adj0000002", minutes=60),
    ]
    assert [h.session_id for h in _spacing(sessions).hard_sessions] == ["s_adj0000001"]


# ─── Above-threshold share: the number that must NOT have moved ───────────────


def test_sweet_spot_minutes_stay_in_the_middle_zone_domain():
    """90 % FTP is not above-threshold time, and this fix did not make it so."""
    sessions = [
        _sweet_spot("tue", "s_zone000001"),
        _endurance("mon", "s_zone00000a"),
        _endurance("sun", "s_zone00000b"),
    ]
    section = _distribution(sessions)

    bike = next(s for s in section.sports if s.sport == "bike")
    assert {z.zone: z.minutes for z in bike.zones} == {"Z2": 180.0, "Z4": 30.0}
    assert bike.mid_minutes == pytest.approx(30.0)
    assert bike.high_minutes == pytest.approx(0.0)
    assert section.high_share == pytest.approx(0.0)
    assert section.mid_share == pytest.approx(30 / 210, abs=1e-3)


def test_the_two_sections_disagree_honestly_about_a_sweet_spot_week():
    """One week, two true statements: quality present, high-domain share zero."""
    sessions = [
        _sweet_spot("tue", "s_both000001"),
        _endurance("mon", "s_both00000a"),
        _endurance("sun", "s_both00000b"),
    ]
    recovery = _recovery(sessions)
    distribution = _distribution(sessions)

    assert recovery.quality_count_total == 1
    assert distribution.high_share == pytest.approx(0.0)
