"""`plan_validate`'s contract: stored-corpus validation vs submission-only guards.

The served description used to promise "the same hard gate every put runs", which
is false in one specific, load-bearing way: `run_session_checks` runs over the stored
corpus and reports a strength-duration deviation as a WARNING, while
`require_strength_duration_realistic` — same arithmetic, same tolerance band —
REFUSES the same content on submission. The asymmetry is deliberate (a defect
already on record must not deadlock unrelated writes; a session being re-authored
must satisfy the current guard); the promise was the defect (issue #221).

These tests hold the corrected contract in place: `ok` is gone in favour of
`stored_plan_ok`, the description says what that does and does not cover, and
`submission_blockers` answers the other question with the write's own detectors
rather than a second implementation of them.
"""

from __future__ import annotations

import pytest
import yaml

from traen.app import tools
from traen.app.mcp.toolspec import description_for
from traen.plan.schema import PlannedSession, WeekFile
from traen.plan.validation import (
    check_strength_duration_realism,
    require_strength_duration_realistic,
    submission_blockers,
)


def _strength(duration: float, *, sets: int = 3, exercises: int = 5, title: str = "Lower strength",
              session_id: str | None = None) -> PlannedSession:
    """The issue's synthetic session: five bilateral must-do lifts, 3 min rest.

    The doses declare no timing, so the work is costed at the default — but the
    PRESCRIBED rest alone comes to 30 min, which is what makes a 10 min claim a
    refusal rather than an argument with the estimator (issue #261).
    """
    return PlannedSession(
        id=session_id,
        day="tue", sport="strength", title=title, purpose="maintenance",
        prescription={
            "description": "Synthetic validation example",
            "general_info": {
                "title": title, "purpose": "maintenance", "workout_type": "lower",
                "estimated_duration_minutes": duration,
                "equipment_needed": ["barbell"], "difficulty": 6,
            },
            "blocks": [{
                "block_type": "main", "title": "Main",
                "format": {"kind": "straight_sets"},
                "items": [{
                    "type": "exercise", "title": f"Lift {i}", "priority": "must_do",
                    "dose": {"mode": "reps", "sets": sets, "side": "bilateral",
                             "rest_after_item_seconds": 180},
                } for i in range(exercises)],
            }],
        },
    )


def _week_yaml(iso_week: str, *sessions: PlannedSession) -> str:
    return yaml.safe_dump(
        {
            "iso_week": iso_week,
            "sessions": [s.model_dump(mode="json", exclude_none=True) for s in sessions],
        },
        sort_keys=False,
    )


# ── the fixture from the issue, as a regression test ─────────────────────────


def test_a_stored_warning_and_a_submission_refusal_are_one_finding():
    """Issue #221's executable fixture. Before: the stored corpus said WARNING,
    the write said REFUSED, and nothing in the tool contract connected the two —
    a caller reading `ok: true` had no way to know the same session was
    unwritable. After: `submission_blockers` names it, off the gate's own verdict.
    """
    session = _strength(10.0)
    week = WeekFile(iso_week="2026-W37", sessions=[session])

    # 1. The stored corpus: advisory, so it deadlocks no unrelated write.
    stored = check_strength_duration_realism([week])
    assert [(v.code, v.severity) for v in stored] == [
        ("STRENGTH_DURATION_UNDERESTIMATED", "warning")
    ]

    # 2. The submission: refused, on the same band and the same arithmetic.
    with pytest.raises(ValueError) as refusal:
        require_strength_duration_realistic([session], scope="synthetic draft")
    assert "about 30 min" in str(refusal.value)  # the DECLARED minimum

    # 3. Which is now readable WITHOUT attempting the write.
    (blocker,) = submission_blockers(week.sessions, where=f"week:{week.iso_week}")
    assert blocker.code == "STRENGTH_DURATION_UNDERESTIMATED"
    assert blocker.location == "week:2026-W37/session:Lower strength"
    assert "about 30 min" in blocker.message  # the computed declared minimum
    assert "estimated_duration_minutes" in blocker.message  # the repair


def test_the_preview_and_the_refusal_cannot_disagree():
    """One enumerator per guard, two spendings of it: the finding a caller is
    shown is byte-identical to the refusal the write raises. Two implementations
    of the same arithmetic is exactly how a preview starts lying."""
    for authored in (10.0, 40.0, 120.0):
        session = _strength(authored)
        found = submission_blockers([session], where="week:2026-W37")
        try:
            require_strength_duration_realistic([session], scope="week:2026-W37")
            refused = None
        except ValueError as exc:
            refused = str(exc)
        assert bool(found) == (refused is not None), f"{authored} min disagreed"
        if refused is not None:
            assert refused == f"week:2026-W37: {found[0].message}"


def test_a_valid_session_reports_no_blocker():
    """The honest number passes both halves — the guard is not being widened."""
    assert submission_blockers([_strength(49.0)], where="week:2026-W37") == []


def test_a_heuristic_shortfall_is_a_violation_and_not_a_blocker():
    """The two lists answer different questions, and issue #261 put a case
    BETWEEN them: 34 min against 30 min of prescribed rest is inside the band on
    the author's own numbers, so it is reported as a violation and refused by
    nothing. A caller that reads `submission_blockers` as "every complaint" would
    be as wrong as one that read `stored_plan_ok` as "this will write"."""
    session = _strength(34.0)
    week = WeekFile(iso_week="2026-W37", sessions=[session])
    assert [(v.code, v.severity) for v in check_strength_duration_realism([week])] == [
        ("STRENGTH_DURATION_OPTIMISTIC", "warning")
    ]
    assert submission_blockers([session], where="week:2026-W37") == []
    require_strength_duration_realistic([session], scope="week:2026-W37")


def test_every_submission_only_guard_is_covered_not_just_strength():
    """A write runs three guards on the sessions it is handed. A preview that
    predicted one of them would be the same kind of half-true promise this issue
    is about, so the enumeration is the guard list itself."""
    test_marker = PlannedSession(
        day="wed", sport="run", title="FTP test", purpose="threshold test",
        prescription={
            "description": "ramp to failure",
            "general_info": {
                "title": "FTP test", "purpose": "threshold test", "workout_type": "test",
                "estimated_duration_minutes": 60.0, "difficulty": 8,
            },
            "session_structure": [{
                "type": "segment", "name": "Ramp", "intent": "work", "activity": "run",
                "prescription": {"mode": "time", "time_minutes": 60.0},
            }],
        },
    )
    fuelling = PlannedSession(
        day="sat", sport="bike", title="Long ride", purpose="aerobic base",
        prescription={
            "description": "steady endurance, take ~60 g carbs/h from the first hour",
            "general_info": {
                "title": "Long ride", "purpose": "aerobic base", "workout_type": "endurance",
                "estimated_duration_minutes": 180.0, "difficulty": 5,
            },
            "session_structure": [{
                "type": "segment", "name": "Steady", "intent": "work", "activity": "ride",
                "prescription": {"mode": "time", "time_minutes": 180.0},
            }],
        },
    )
    codes = [
        b.code
        for b in submission_blockers([test_marker, fuelling, _strength(10.0)], where="week:2026-W37")
    ]
    assert codes == [
        "TEST_PROTOCOL_MARKER",
        "FUELLING_IN_PROSE",
        "STRENGTH_DURATION_UNDERESTIMATED",
    ]


# ── the served contract ──────────────────────────────────────────────────────


def test_the_published_audit_does_not_promise_the_put_gate():
    """The description is the contract on every surface (`description_for` is what
    /mcp publishes), so the false promise must not move into the published audit."""
    assert "the same hard gate every put runs" not in description_for(tools.plan_audit)


# ── the tool payload, over a real store ──────────────────────────────────────


