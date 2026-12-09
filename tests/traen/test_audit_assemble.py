"""The pure orchestration over all five sections: ``assemble_dated_audit``, what
``plan_audit`` publishes."""

from __future__ import annotations

import datetime as dt
from types import SimpleNamespace
from typing import get_args

from tests.traen.audit_yaml import endurance_session, week_yaml
from tests.traen.dated_audit import dated_audit
from tests.traen.plan_rows import parse_week_text
from traen.analytics.audit.models import FlagCode
from traen.enums import SportType

_ISO = "2026-W28"  # Monday 2026-07-06
# The assembler's second clock (issue #226): stated because the assembler requires
# it rather than defaulting to the week, which is the whole point of the fix.
_EVIDENCE = dt.date(2026, 7, 6)
_PROFILE = {"threshold_speed": 4.0, "ftp": 250.0, "css": 1.3}


def _act(day: dt.date, minutes: int):
    return SimpleNamespace(
        sport_type=SportType("run"),
        started_at=dt.datetime.combine(day, dt.time(8), tzinfo=dt.timezone.utc),
        duration_minutes=minutes,
        load_score=50.0,
        distance_meters=None,
        distance_km=None,
    )


def test_the_published_audit_populates_every_section_and_serves_the_published_flags():
    """The same week through the published audit: every section's numbers, and the flags —
    the running spike and the stale anchor here, concatenated from the ramp and the
    anchors."""
    week = parse_week_text(week_yaml(_ISO, [
        endurance_session(sport="run", day="tue", minutes=90, workout_type="hills",
                          sid="s_asm0000001", percent=100.0),
    ]))
    activities = [_act(dt.date(2026, 6, 9) + dt.timedelta(days=7 * i), 60) for i in range(4)]

    report = dated_audit(
        week, evidence_date=_EVIDENCE, drafted=False, activities=activities, profile=_PROFILE,
        anchor_staleness={"threshold_pace": "stale"},
    )

    assert (report.start, report.end, report.evidence_date) == (dt.date(2026, 7, 6), dt.date(2026, 7, 12), _EVIDENCE)
    (audited,) = report.weeks
    assert audited.iso_week == _ISO

    run_ramp = next(s for s in audited.ramp.sports if s.sport == "run")
    assert run_ramp.planned_minutes == 90.0
    assert run_ramp.baseline_weekly_minutes_28d == 60.0  # context, never divided into a ratio
    assert run_ramp.planned_tss > 0.0

    assert len(audited.spacing.hard_sessions) == 1
    assert audited.recovery.rest_days == 6
    assert [row.session_id for row in audited.prescription.sessions] == ["s_asm0000001"]

    codes = {f.code for f in audited.flags}
    assert {"LONG_RUN_SPIKE", "STALE_ANCHOR_TARGETS"} <= codes <= set(get_args(FlagCode))


def test_the_published_audit_serves_the_hard_sessions_of_consecutive_days_and_no_flag():
    """Two hard runs on consecutive days: the published audit serves the two hard sessions
    it read, and no spacing flag (D4; the spacing builder's own flags left in WP30 step 6).
    The 30 days before hold no run, so the spike check's info says it has no reference."""
    week = parse_week_text(week_yaml(_ISO, [
        endurance_session(sport="run", day="tue", minutes=50, workout_type="hills", sid="s_asm0000002",
                          percent=105.0),
        endurance_session(sport="run", day="wed", minutes=50, workout_type="hills", sid="s_asm0000003",
                          percent=105.0),
    ]))
    (audited,) = dated_audit(week, evidence_date=_EVIDENCE, profile=_PROFILE).weeks
    assert [(f.code, f.severity) for f in audited.flags] == [("LONG_RUN_SPIKE", "info")]
    assert "no run on record in the last 30 days" in audited.flags[0].message
    assert [h.session_id for h in audited.spacing.hard_sessions] == ["s_asm0000002", "s_asm0000003"]
