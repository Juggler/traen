"""An unresolved session duration must not take the whole audit report down.

`estimated_duration_minutes` is `float | None` — derived at write time and left
None when derivation fails, which validation reports as DURATION_UNRESOLVED (a
warning, so the session reaches the store). `session_minutes` did `float(None)`
with no guard, so ONE such session raised TypeError out of four of the five
audit sections. It was found by censusing production for gap 20, not by a test:
`plan_audit(2026-W30)` returned no report at all.

These tests pin both halves — the sections survive, AND the day holding the
unknown is never reported as fitting.
"""

from __future__ import annotations

import datetime as dt

from tests.traen.audit_yaml import endurance_session, week_before, week_yaml
from tests.traen.dated_audit import audited_week, dated_audit
from tests.traen.plan_rows import parse_week_text
from traen.analytics.audit.common import session_minutes, unresolved_duration
from traen.analytics.audit.ramp import build_ramp_section
from traen.analytics.audit.recovery import build_recovery_section
from traen.analytics.audit.spacing import build_spacing_section

_ISO = "2026-W28"
# Inert for these fixtures (no anchor staleness), but required: the assembler takes an
# evidence date rather than reusing the audited week as a clock (issue #226).
_EVIDENCE = dt.date(2026, 7, 6)

# The live case: a swim added by /modify whose duration lives in its title
# ("~60 min") rather than in a structured field, so nothing could derive it.
_UNRESOLVED = endurance_session(
    sport="swim", day="thu", minutes=None, workout_type="aerobic_endurance",
    sid="s_unres00001", title="Easy technique swim",
)


def _week(sessions):
    return parse_week_text(week_yaml(_ISO, sessions))


def test_session_minutes_returns_zero_and_the_companion_says_why():
    week = _week([_UNRESOLVED])
    (session,) = week.sessions
    assert session_minutes(session) == 0.0
    assert unresolved_duration(session) is True


def test_a_resolved_session_is_not_reported_as_unresolved():
    """The control. Without it the predicate could return True always."""
    week = _week([
        endurance_session(sport="run", day="thu", minutes=45, workout_type="easy", sid="s_unres00002"),
    ])
    (session,) = week.sessions
    assert session_minutes(session) == 45.0
    assert unresolved_duration(session) is False


def test_every_section_that_calls_session_minutes_survives():
    """Ramp calls it (spacing did, until WP30 step 6; the availability section did, until
    WP29 step 6c), and recovery and spacing read the same sessions. Before the guard each caller raised TypeError;
    distribution.py was the only caller that guarded."""
    week = _week([_UNRESOLVED])
    build_ramp_section(
        week=week, prev_week=week_before(week), baselines={}, estimates=[],
    )
    build_recovery_section(week=week, prev_week=week_before(week), daily_tss={})
    build_spacing_section(week=week, prev_week=week_before(week))


def test_the_whole_report_says_the_other_sections_are_incomplete():
    """Availability marks the affected DAYS itself; ramp, recovery and spacing
    cannot — they consume the same 0.0 as an exact duration and publish exact
    numbers from it (understated volume reads as a low ramp or a deeper deload
    than was planned). So the caveat is stated once, on the week the published
    audit reports (``plan_audit``).
    """
    report = audited_week(dated_audit(_week([_UNRESOLVED]), evidence_date=_EVIDENCE, drafted=False))
    (note,) = [n for n in report.notes if "DURATION_UNRESOLVED" in n]
    assert "lower bound" in note.lower()
    for section in ("ramp", "recovery", "spacing"):
        assert section in note
    assert "Easy technique swim" in note


def test_a_clean_week_gets_no_incompleteness_note():
    """The control: without it the note could be unconditional."""
    report = audited_week(dated_audit(
        _week([endurance_session(sport="run", day="thu", minutes=45, workout_type="easy", sid="s_unres00004")]),
        evidence_date=_EVIDENCE, drafted=False,
    ))
    assert not [n for n in report.notes if "DURATION_UNRESOLVED" in n]


# The ``other`` sport has no ``general_info``: its prescription is a flat
# ``duration_minutes``. Reading ``general_info`` unguarded raised AttributeError
# from every section — and, through the week writer's availability fit (gone since
# WP29 step 6c), refused to author any week holding a yoga session into a plan with a budget (#307).
_OTHER = (
    "  - id: s_other00001\n"
    "    day: thu\n"
    "    sport: other\n"
    "    title: Easy yoga\n"
    "    purpose: mobility\n"
    "    prescription:\n"
    "      description: easy flow\n"
    "      duration_minutes: 30\n"
    "      effort: easy\n"
    "      activity_type: yoga\n"
)


def test_the_other_sport_carries_its_flat_duration_and_every_section_survives_it():
    week = _week([_OTHER])
    (session,) = week.sessions
    assert session_minutes(session) == 30.0
    assert unresolved_duration(session) is False
    build_ramp_section(
        week=week, prev_week=week_before(week), baselines={}, estimates=[],
    )
    build_recovery_section(week=week, prev_week=week_before(week), daily_tss={})
    build_spacing_section(week=week, prev_week=week_before(week))
