"""Readiness rules — the structured weekly → daily edge (#362), as the plan's data model.

A rule is a record on the week (``readiness_rules``) and what a daily did with it is a row
(``rule_outcomes``). The in-app agents that authored and evaluated them were deleted on
2026-10-29, and the week writer and the CLI week table that rendered them on 2026-11-13
(WP29 step 6c); the fields stay as the data model (decision D9):

1. the schema — closed vocabularies and the structural refusals, at the boundary;
2. a later session write keeps the stored rules, and stranding one is never a refusal.
"""

from __future__ import annotations

import datetime as dt

import pytest
import time_machine
from pydantic import ValidationError
from sqlalchemy import select

from tests.traen.audit_yaml import endurance_session, week_yaml
from tests.traen.plan_seed import remove_session, seed_week, validate_stored_plan, write_session
from traen.app.surface import use_tool_caller
from traen.app.tools import plan as plan_tools
from traen.db.coach_models import PlanWeek
from traen.db.context import DEFAULT_ATHLETE_ID, use_athlete
from traen.db.session import open_session
from traen.db.tenancy import provision_user, use_subject
from traen.plan.file_io import PlanLoadError
from traen.plan.schema import RULE_STATS, WeekFile

SUBJECT = "github|readiness-rules"
ISO = "2026-W41"  # Monday 2026-10-05 .. Sunday 2026-10-11
TUE = "s_rls0000001"
THU = "s_rls0000002"
SAT = "s_rls0000003"
UTC = dt.timezone.utc
SUNDAY_AUTHORING = dt.datetime(2026, 10, 4, 18, 0, tzinfo=UTC)


@pytest.fixture(autouse=True)
def _subject():
    """A session write names its surface."""
    provision_user(SUBJECT, athlete_id=DEFAULT_ATHLETE_ID)
    with use_subject(SUBJECT), use_tool_caller("chat"):
        yield


def _tue(sid: str | None = TUE) -> str:
    return endurance_session(sport="run", day="tue", minutes=45, workout_type="easy", sid=sid or "", title="Easy run")


def _thu(sid: str | None = THU) -> str:
    return endurance_session(
        sport="run", day="thu", minutes=60, workout_type="hills", sid=sid or "", title="Tempo run", percent=100.0,
    )


def _rule(
    *,
    rule_id: str = "tue-rpe-thu-tempo",
    target: str | int = THU,
    of: str | int = TUE,
    read: str = "session_report",
    stat: str = "session_rpe",
    relation: str = ">",
    value: float = 7,
    rung: str = "trim_volume",
    magnitude: str | None = "-20% volume",
    evaluate_on: str = "2026-10-07",
    expires: str = "2026-10-08",
    when_missing: str = "skip",
) -> str:
    action = f"{{rung: {rung}" + (f', magnitude: "{magnitude}"' if magnitude else "") + "}"
    return (
        f"  - id: {rule_id}\n"
        f"    target: {target}\n"
        f'    condition: {{read: {read}, stat: {stat}, relation: "{relation}", value: {value}, of: {of}}}\n'
        f"    action: {action}\n"
        f"    evaluate_on: {evaluate_on}\n"
        f"    expires: {expires}\n"
        f"    when_missing: {when_missing}\n"
    )


def _week(sessions: list[str], rules: list[str] | None = None) -> str:
    text = week_yaml(ISO, sessions)
    if rules is not None:
        text += "readiness_rules:" + ("\n" + "".join(rules) if rules else " []\n")
    return text


def _put(text: str, reason: str = "weekly: plan the week", *, new: bool = False) -> dict:
    return seed_week(text, base_revision="new" if new else None, reason=reason)


def _row() -> dict:
    with use_athlete(DEFAULT_ATHLETE_ID), open_session() as s:
        row = s.execute(select(PlanWeek).where(PlanWeek.iso_week == ISO)).scalar_one()
        return {
            "rules": row.readiness_rules, "outcomes": row.rule_outcomes, "revision": row.revision,
            "notes": row.notes, "structure": row.structure,
        }


# ── 1. the schema ────────────────────────────────────────────────────────────


def _model(rules: list[str], sessions: list[str] | None = None) -> WeekFile:
    from tests.traen.plan_rows import parse_week_text

    return parse_week_text(_week(sessions if sessions is not None else [_tue(), _thu()], rules))


def test_a_rule_parses_with_its_closed_vocabularies_and_a_position_reference():
    week = _model([_rule(target=2, of=1)])
    [rule] = week.readiness_rules
    assert (rule.target, rule.condition.of) == (2, 1)
    assert rule.condition.relation == ">" and rule.condition.value == 7.0
    assert rule.action.rung == "trim_volume" and rule.when_missing == "skip"
    assert (rule.evaluate_on, rule.expires) == (dt.date(2026, 10, 7), dt.date(2026, 10, 8))


def test_a_finding_rule_reads_the_finding_kinds_stored_weeks_were_written_with():
    """The record that held the findings is gone; stored rules still name these kinds."""
    assert RULE_STATS["assessment_finding"] == (
        "hr_kinetics", "output_stability", "output_fade", "recovery_hr", "drift", "execution_deviation",
        "measurement_quality", "comparison_prior_sessions", "athlete_report", "conditions", "next_day_response",
    )
    week = _model([_rule(read="assessment_finding", stat="next_day_response", relation=">=", value=1)])
    assert week.readiness_rules[0].condition.stat == "next_day_response"


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"stat": "hrv"}, "not a session_report statistic"),
        ({"read": "wellness", "stat": "session_rpe", "of": "2026-10-07"}, "not a wellness statistic"),
        ({"read": "assessment_finding", "stat": "fade"}, "not a assessment_finding statistic"),
        ({"relation": "=="}, "relation"),
        ({"evaluate_on": "2026-10-09", "expires": "2026-10-08"}, "after expires"),
        ({"read": "wellness", "stat": "overnight_hrv", "of": TUE}, "ISO date"),
        ({"of": "tuesday"}, "1-based position"),
        ({"target": "thursday"}, "1-based position"),
        ({"rung": "cancel"}, "rung"),
        ({"when_missing": "guess"}, "when_missing"),
        ({"rule_id": "Tue RPE"}, "id"),
    ],
)
def test_the_boundary_refuses_a_rule_outside_its_vocabularies(overrides, message):
    with pytest.raises(PlanLoadError, match=message):
        _model([_rule(**overrides)])


def test_the_week_refuses_duplicate_ids_a_position_it_does_not_carry_and_a_doubled_outcome():
    with pytest.raises(PlanLoadError, match="duplicate rule id"):
        _model([_rule(), _rule(target=1, of=2)])
    with pytest.raises(PlanLoadError, match="carries 2 session"):
        _model([_rule(target=3)])
    with pytest.raises(ValidationError, match="more than one outcome"):
        WeekFile.model_validate({
            "iso_week": ISO,
            "rule_outcomes": [
                {"rule_id": "r", "date": "2026-10-07", "outcome": "fired", "observed": "rpe 8"},
                {"rule_id": "r", "date": "2026-10-07", "outcome": "not_fired", "observed": "rpe 5"},
            ],
        })


# ── 2. a session write ─────────────────────────────────────────────────────────────────────────────────


def test_a_session_edit_keeps_the_rules_and_stranding_one_is_an_advisory_not_a_refusal():
    with time_machine.travel(SUNDAY_AUTHORING, tick=False):  # the week lies ahead: a past day is closed
        _session_edit_keeps_the_rules_()


def _session_edit_keeps_the_rules_():
    _put(_week([_tue(), _thu()], [_rule()]), new=True)
    before = _row()
    session = plan_tools.plan_session(THU)
    moved = session["session_yaml"].replace("day: thu", "day: fri")
    write_session(moved, base_revision=session["base_revision"], reason="moved Thursday to Friday")
    assert _row()["rules"] == before["rules"]

    # Deleting the session a rule reads lands, and the stored week still loads: a session write
    # cannot touch the rule, so it is not refused.
    tue = plan_tools.plan_session(TUE)
    remove_session(TUE, base_revision=tue["base_revision"], reason="dropped Tuesday")
    validated = validate_stored_plan()
    assert validated["stored_plan_ok"] is True
