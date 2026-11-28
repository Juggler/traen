"""Gap 12: the fuelling comparison on the execution report — adjacency, no verdict.

`_session_report` is the ONE place that already holds both halves (the planned
session and the matched activity's post-session record), so the comparison is
asserted there directly, on transient objects. The load-bearing assertion is
the negative one: a fuelling plan changes NOTHING about scores, verdicts or
status — fuelling is reported, never scored.
"""

from __future__ import annotations

import datetime as dt

from traen.analytics.execution import _session_report
from traen.analytics.week import PlannedSessionEntry
from traen.db.models import ActivityResult
from traen.db.session_report_models import SessionReport
from traen.enums import SportType
from traen.plan.prescriptions.bike import BikeGeneralInfo, BikeSession
from traen.plan.schema import PlannedSession

_FUELLING = {
    "carbs_g_per_h": {"min": 60, "max": 60},
    "fluid_ml_per_h": {"min": 500, "max": 750},
    "notes": "start in hour 1",
}


def _planned(fuelling: dict | None) -> PlannedSession:
    return PlannedSession(
        id="s_feed000001", day="sun", sport="bike", title="Long ride", purpose="aerobic",
        prescription=BikeSession(
            description="steady",
            general_info=BikeGeneralInfo(
                title="Long ride", purpose="aerobic", workout_type="endurance",
                estimated_duration_minutes=360.0, difficulty=3,
            ),
            session_structure=[],
            fuelling=fuelling,
        ),
    )


def _entry(*, executed: bool, matched: str | None) -> PlannedSessionEntry:
    return PlannedSessionEntry(
        id="s_longride01", date=dt.date(2026, 7, 5), weekday="Sun",
        sport="bike", title="Long ride", purpose="aerobic", duration_minutes=360.0,
        executed=executed, matched_activity_id=matched,
    )


def _activity(minutes: int = 360) -> ActivityResult:
    # Transient — _session_report only reads attributes.
    return ActivityResult(
        sport_type=SportType.BIKE,
        started_at=dt.datetime(2026, 7, 5, 8, 0, tzinfo=dt.timezone.utc),
        duration_minutes=minutes, generated_by="test",
    )


def _report(**kw) -> SessionReport:
    return SessionReport(source="dashboard", **kw)


def _assemble(planned, activity, record):
    return _session_report(
        _entry(executed=activity is not None,
               matched="aid-1" if activity is not None else None),
        planned, activity,
        as_of=dt.date(2026, 7, 6), metrics={}, profile={}, zone_sets={},
        session_report=record,
    )


def test_both_halves_present_and_neither_resolved():
    report = _assemble(_planned(_FUELLING), _activity(), _report(carbs_g=120.0, fluid_ml=2000.0))
    cmp = report.fuelling
    assert cmp is not None
    assert cmp.prescribed.summary() == "60 g/h · 500-750 ml/h"
    # The recorded side is gap 9's own view: totals + derived rates + band.
    assert cmp.recorded.carbs_g == 120.0
    assert cmp.recorded.carbs_g_per_h == 20.0        # 120 g over 6 h
    assert cmp.recorded.band == "very_high"
    # No third field: adjacency IS the comparison. A delta against a RANGE would
    # need a reference point nobody has licensed.
    assert set(type(cmp).model_fields) == {"prescribed", "recorded"}


def test_each_half_alone_still_emits():
    plan_only = _assemble(_planned(_FUELLING), _activity(), None)
    assert plan_only.fuelling.prescribed is not None
    assert plan_only.fuelling.recorded is None

    record_only = _assemble(_planned(None), _activity(), _report(carbs_g=0.0))
    assert record_only.fuelling.prescribed is None
    assert record_only.fuelling.recorded.carbs_g == 0.0   # zero is an answer

    neither = _assemble(_planned(None), _activity(), None)
    assert neither.fuelling is None


def test_a_planned_session_with_no_activity_reports_the_plan_unrecorded():
    report = _session_report(
        _entry(executed=False, matched=None), _planned(_FUELLING), None,
        as_of=dt.date(2026, 7, 6), metrics={}, profile={}, zone_sets={},
        session_report=None,
    )
    assert report.fuelling.prescribed is not None
    assert report.fuelling.recorded is None


def test_fuelling_reaches_no_score_no_verdict_no_status():
    """The negative control: byte-identical execution judgment with and without
    a fuelling plan and a fuelling record."""
    with_f = _assemble(_planned(_FUELLING), _activity(), _report(carbs_g=120.0))
    without = _assemble(_planned(None), _activity(), None)
    for field in ("status", "scores", "adherence_score", "adherence_verdict", "deltas", "flags"):
        assert getattr(with_f, field) == getattr(without, field), field
