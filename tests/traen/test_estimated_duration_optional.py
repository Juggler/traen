"""estimated_duration_minutes is optional on run/bike/swim (it is derived),
still required on strength, and the planned-minutes reader tolerates its absence."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from traen.analytics.audit.common import session_minutes
from traen.plan.prescriptions.run import RunSession
from traen.plan.prescriptions.strength import StrengthSession
from traen.plan.schema import PlannedSession, WeekFile
from traen.plan.validation import run_session_checks


def test_run_general_info_allows_omitted_duration():
    session = RunSession.model_validate({
        "description": "d",
        "general_info": {"title": "T", "purpose": "p", "workout_type": "easy", "difficulty": 3},
        "session_structure": [{"type": "segment", "name": "run", "intent": "work",
                               "prescription": {"mode": "time", "time_minutes": 40}}],
    })
    assert session.general_info.estimated_duration_minutes is None


def test_strength_still_requires_duration():
    with pytest.raises(ValidationError):
        StrengthSession.model_validate({
            "description": "d",
            "general_info": {"title": "T", "purpose": "p", "workout_type": "strength", "difficulty": 3},
            "blocks": [],
        })


def test_the_minutes_reader_treats_missing_duration_as_zero():
    ps = PlannedSession.model_validate({
        "id": "s_0000000001", "day": "mon", "sport": "run", "title": "T", "purpose": "p",
        "prescription": {
            "description": "d",
            "general_info": {"title": "T", "purpose": "p", "workout_type": "easy", "difficulty": 3},
            "session_structure": [{"type": "segment", "name": "run", "intent": "work",
                                   "prescription": {"mode": "time", "time_minutes": 40}}],
        },
    })
    assert session_minutes(ps) == 0.0  # None -> 0.0, no crash


def test_the_minutes_reader_handles_other_session_duration_minutes():
    ps = PlannedSession.model_validate({
        "id": "s_0000000002", "day": "tue", "sport": "other", "title": "Yoga", "purpose": "mobility",
        "prescription": {"description": "d", "duration_minutes": 30.0, "effort": "easy", "activity_type": "yoga"},
    })
    # Other has no general_info; reader must fall back to duration_minutes.
    assert session_minutes(ps) == 30.0
    # And a full run over a week containing an Other session must not crash.
    run_session_checks([WeekFile(iso_week="2026-W28", sessions=[ps])])
