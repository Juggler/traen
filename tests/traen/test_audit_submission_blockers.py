"""The draft audit exposes the write refusals it can predict (issue #222).

`b5ff3d60:.claude/commands/weekly.md` made auditing W+1 and W+2 mandatory BEFORE committing
them, which made `plan_audit(week_yaml=…)` the prescribed pre-write feedback path.
It parsed a strength session whose claimed duration a write would refuse and said
nothing about it: the run discovered the refusal on the write and had to re-plan its
time budget. Measured in 11 of 20 independent weekly runs.

The report now carries `submission_blockers` — the put verbs' own submission-only
guards, run over the audited sessions. Two properties carry the design:

- it is NOT a flag. A flag is a coaching judgment to revise or consciously accept;
  a blocker is a refusal the write already raises on this content.
- it owns no arithmetic. The codes, the tolerance band and the computed totals come
  from the guards themselves, so the preview cannot drift from the refusal.

And what it deliberately does not claim: a clean audit is not a prediction that a
write succeeds, and the audit still never blocks anything.
"""

from __future__ import annotations

import datetime as dt

import pytest
import time_machine

from tests.traen.dated_audit import dated_audit
from tests.traen.plan_brief_token import current_brief
from traen.app import tools
from traen.app.mcp.toolspec import description_for, schema_for
from traen.app.surface import use_tool_caller
from traen.db.coach_models import PlanRevision, PlanSession, PlanWeek
from traen.db.context import use_athlete
from traen.db.session import get_engine, session_scope
from traen.db.tenancy import provision_user, resolve_athlete_id, use_subject
from traen.plan.schema import PlannedSession, WeekFile
from traen.plan.validation import (
    STRENGTH_DURATION_OVER_TOLERANCE_MINUTES,
    STRENGTH_DURATION_UNDER_TOLERANCE_MINUTES,
    require_strength_duration_realistic,
)

#: 5 exercises x 3 sets at 3 min rest: 10 min work + 5 min set-up + 30 min rest
#: + 4 min moving between exercises. The issue's synthetic session, and the
#: number both halves of the guard compute.
COSTED_MINUTES = 49.0
#: The part of that the doses DECLARE — the prescribed rest, here — which is the
#: number the under-side refusal is argued from (issue #261). The rest of the
#: total is the estimator's own allowance and is reported, never enforced.
DECLARED_MINUTES = 30.0


def _strength(duration: float, *, title: str = "Synthetic strength session") -> PlannedSession:
    return PlannedSession(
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
                    "dose": {"mode": "reps", "sets": 3, "side": "bilateral",
                             "rest_after_item_seconds": 180},
                } for i in range(5)],
            }],
        },
    )


def _audit(session: PlannedSession):
    """The issue's fixture, through the published audit: a pure audit of the session as a
    draft's one item (Tuesday 8 September), no DB, no season plan."""
    return dated_audit(
        WeekFile(iso_week="2026-W37", sessions=[session]),
        # W37's own Monday: required rather than defaulted from the week (issue #226).
        evidence_date=dt.date(2026, 9, 7), anchor_staleness={},
    )


def _flag_codes(report) -> list[str]:
    return [f.code for week in report.weeks for f in week.flags]


# ── the fixture from the issue, as a regression test ─────────────────────────


def test_an_underestimated_draft_names_the_refusal_before_the_write():
    """Issue #222's executable fixture. Before: `flags` was empty and nothing in
    the report mentioned a blocker the write would raise. After: the blocker is
    there, with its location, its computed total and the repair."""
    report = _audit(_strength(10.0))

    assert _flag_codes(report) == []  # still no advisory to raise here
    (blocker,) = report.submission_blockers
    assert blocker.code == "STRENGTH_DURATION_UNDERESTIMATED"
    assert blocker.location == "items[0] 2026-09-08/session:Synthetic strength session"
    assert f"about {DECLARED_MINUTES:.0f} min" in blocker.message  # the declared minimum
    assert (
        "10 min work + 5 min set-up + 30 min rest between sets + 4 min moving"
        in blocker.message
    )
    assert f"~{COSTED_MINUTES:.0f}" in blocker.message  # ...and the full estimate
    assert "raise general_info.estimated_duration_minutes" in blocker.message  # the repair

    # And it is exactly what the write says, not a second opinion about it.
    with pytest.raises(ValueError) as refusal:
        require_strength_duration_realistic([_strength(10.0)], scope="week:2026-W37")
    assert str(refusal.value) == f"week:2026-W37: {blocker.message}"


def test_an_overestimated_draft_exposes_the_other_edge_and_its_own_repair():
    """The band has two edges and the audit spends both — an inflated number
    books a window the session does not need. Its repair is not the shortfall's."""
    (blocker,) = _audit(
        _strength(COSTED_MINUTES + STRENGTH_DURATION_OVER_TOLERANCE_MINUTES + 1)
    ).submission_blockers
    assert blocker.code == "STRENGTH_DURATION_OVERESTIMATED"
    assert f"about {COSTED_MINUTES:.0f} min" in blocker.message
    assert "author the work that fills the window" in blocker.message
    assert "cut sets" not in blocker.message


def test_a_valid_draft_reports_neither_and_the_band_is_unchanged():
    """No weakening and no widening: the audit reads the same tolerance band, so
    a number inside it is silent on both edges and one step outside is not."""
    assert _audit(_strength(COSTED_MINUTES)).submission_blockers == []
    for edge in (
        COSTED_MINUTES - STRENGTH_DURATION_UNDER_TOLERANCE_MINUTES,
        COSTED_MINUTES + STRENGTH_DURATION_OVER_TOLERANCE_MINUTES,
        DECLARED_MINUTES - STRENGTH_DURATION_UNDER_TOLERANCE_MINUTES,
        # One step past the ESTIMATE's under edge is a warning, not a blocker:
        # the shortfall lives in the allowance, not in the prescription.
        COSTED_MINUTES - STRENGTH_DURATION_UNDER_TOLERANCE_MINUTES - 1,
    ):
        assert _audit(_strength(edge)).submission_blockers == [], f"{edge} min"
    assert [b.code for b in _audit(
        _strength(DECLARED_MINUTES - STRENGTH_DURATION_UNDER_TOLERANCE_MINUTES - 1)
    ).submission_blockers] == ["STRENGTH_DURATION_UNDERESTIMATED"]


def test_a_blocker_is_not_filed_as_an_advisory_flag():
    """The distinction the issue asks for, asserted where it could regress: a
    coach may accept a flag and move on — accepting a blocker just fails later. Nor is
    it repeated as a warning, the audit's other advisory list."""
    report = _audit(_strength(10.0))
    assert report.submission_blockers and not _flag_codes(report)
    assert "STRENGTH_DURATION" not in " ".join([*_flag_codes(report), *(w.code for w in report.warnings)])


# ── the served contract ──────────────────────────────────────────────────────


def test_the_served_description_separates_prediction_from_the_gate():
    served = description_for(tools.plan_audit)
    # What a put would refuse about the content, kept apart from the advice the coach
    # weighs (the tokens and the past/done guard are the write's alone: the contract).
    assert "submission_blockers are content put_sessions would refuse" in served
    assert "flags and warnings are advisory" in served
    # ...and the promise it keeps making: a draft is read, never written.
    assert "nothing is written" in schema_for(tools.plan_audit)["properties"]["draft"]["description"]


# ── read-only, over a real store ─────────────────────────────────────────────


#: W37's own Monday, midday UTC: the tool resolves its evidence date from the WALL CLOCK
#: (`athlete_today()`, #234), so a test that inspects its report pins it. Midday so a
#: Copenhagen box and a UTC runner agree.
_AUDIT_CLOCK = dt.datetime(2026, 9, 7, 12, 0, tzinfo=dt.timezone.utc)


def test_auditing_a_blocked_draft_writes_nothing(tmp_path):
    """Draft review stays read-only and tenant-scoped: a draft that the write
    would REFUSE is still only inspected — no week row, no session, no revision —
    and the put stays fail-closed on the same content."""
    import yaml

    provision_user("github|alice")
    alice = resolve_athlete_id("github|alice")
    item = yaml.safe_dump(
        {**_strength(10.0).model_dump(mode="json", exclude_none=True), "day": "2026-09-08"}, sort_keys=False,
    )

    engine = get_engine()
    with use_athlete(alice), session_scope(engine) as s:
        before = (
            s.query(PlanRevision).count(),
            s.query(PlanWeek).count(),
            s.query(PlanSession).count(),
        )

    with use_subject("github|alice"), time_machine.travel(_AUDIT_CLOCK, tick=False):
        report = tools.plan_audit(draft={"items": [item]})

    assert report["draft"] == {"items": 1, "removed": []}
    assert [b["code"] for b in report["submission_blockers"]] == [
        "STRENGTH_DURATION_UNDERESTIMATED"
    ]

    engine = get_engine()
    with use_athlete(alice), session_scope(engine) as s:
        after = (
            s.query(PlanRevision).count(),
            s.query(PlanWeek).count(),
            s.query(PlanSession).count(),
        )
    assert after == before

    # The audit predicted it; the write is still the thing that refuses it.
    with use_subject("github|alice"), use_tool_caller("mcp"), time_machine.travel(_AUDIT_CLOCK, tick=False):
        with pytest.raises(Exception, match="STRENGTH_DURATION_UNDERESTIMATED"):
            tools.put_sessions(
                items=[{"session_yaml": item, "base_revision": "new"}],
                brief=current_brief(), reason="commit the audited draft",
            )
