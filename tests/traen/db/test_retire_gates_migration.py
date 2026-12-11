"""The migration that retires the gate kind and the planner's rules (``f3c8a5d17e42``, WORKLOG D259, D260).

The test database goes down to the migration's ``down_revision`` (read off the script, never a hardcoded
id), takes stored items the formats no longer parse, and comes back to head: every open gate is withdrawn
in a revision by ``system`` that keeps the rest of its text, a closed gate is left as it is, a planner's
rule reads "not stated" and parses again, a rule the change does not touch keeps its one revision, and
each athlete's changes share one write id of their own. Run again, it changes nothing. Made-up content only.
"""

from __future__ import annotations

import datetime as dt

from alembic.script import ScriptDirectory
from sqlalchemy import select

from alembic import command
from tests.traen.plan_items.examples import MINIMAL, STORED_GATE
from tests.traen.plan_items.seed import seed_gate, seed_item, seed_stored
from traen.db.context import DEFAULT_ATHLETE_ID, use_athlete
from traen.db.migrate import alembic_config
from traen.db.plan_item_models import PlanItem, PlanItemRevision
from traen.db.session import dispose_engines, open_session
from traen.db.tenancy import provision_user
from traen.schemas.plan_items import canonical, parse_item

MIGRATION = "f3c8a5d17e42"
OPEN, PASSED, PLANNER, KEPT, OTHERS = (
    "i_gateopen0001", "i_gatepassed01", "i_ruleplanner1", "i_ruleathlete1", "i_gateothers01")


def _round_trip() -> None:
    """Down below the migration and back to head: the migration runs once on what the store holds."""
    config = alembic_config()
    below = ScriptDirectory.from_config(config).get_revision(MIGRATION).down_revision
    assert isinstance(below, str), "the migration revises exactly one revision"
    try:
        dispose_engines()
        command.downgrade(config, below)
    finally:
        dispose_engines()
        command.upgrade(config, "head")
        dispose_engines()


def _rows(athlete) -> tuple[dict[str, PlanItem], dict[str, list[PlanItemRevision]]]:
    with use_athlete(athlete), open_session() as s:
        items = {row.id: row for row in s.execute(select(PlanItem)).scalars()}
        revisions: dict[str, list[PlanItemRevision]] = {}
        for rev in s.execute(select(PlanItemRevision).order_by(PlanItemRevision.revision)).scalars():
            revisions.setdefault(rev.item_id, []).append(rev)
        s.expunge_all()
    return items, revisions


def test_open_gates_are_withdrawn_and_planner_rules_read_not_stated():
    other = provision_user("test|retire-gates-other")
    planner_rule = {**canonical(parse_item({**MINIMAL["rule"], "id": PLANNER})), "set_by": "planner"}
    with use_athlete(DEFAULT_ATHLETE_ID), open_session() as s:
        seed_gate(s, OPEN, STORED_GATE, due_on=dt.date(2026, 11, 30))
        seed_gate(s, PASSED, {**STORED_GATE, "status": "passed", "evidence": "made up"})
        seed_stored(s, PLANNER, planner_rule, is_open=True)
        seed_item(s, KEPT, MINIMAL["rule"])
    with use_athlete(other), open_session() as s:
        seed_gate(s, OTHERS, STORED_GATE)

    _round_trip()

    items, revisions = _rows(DEFAULT_ATHLETE_ID)
    gate = items[OPEN]
    assert (gate.status, gate.is_open, gate.due_on, gate.revision) == ("withdrawn", False, None, 2)
    assert gate.content == {**STORED_GATE, "status": "withdrawn"}
    first, withdrawn = revisions[OPEN]
    assert first.content == STORED_GATE and withdrawn.content == gate.content
    assert withdrawn.author == "system" and withdrawn.reason.startswith("Gates are retired")

    assert (items[PASSED].status, items[PASSED].revision, len(revisions[PASSED])) == ("passed", 1, 1)

    rule = items[PLANNER]
    assert rule.revision == 2 and rule.content == {**planner_rule, "set_by": "not stated"}
    assert parse_item({**rule.content, "id": PLANNER}).set_by == "not stated"
    kept_planner, now_unstated = revisions[PLANNER]
    assert kept_planner.content["set_by"] == "planner" and now_unstated.author == "system"
    assert now_unstated.reason.startswith("Rules are now set by the athlete or a clinician")
    assert (items[KEPT].revision, len(revisions[KEPT])) == (1, 1)

    # One write per athlete: the default athlete's two changes share a write id, the other's is its own.
    assert withdrawn.write_id == now_unstated.write_id
    other_items, other_revisions = _rows(other)
    assert other_items[OTHERS].status == "withdrawn"
    assert other_revisions[OTHERS][-1].write_id != withdrawn.write_id

    _round_trip()
    again, again_revisions = _rows(DEFAULT_ATHLETE_ID)
    assert {i: row.revision for i, row in again.items()} == {i: row.revision for i, row in items.items()}
    assert sum(map(len, again_revisions.values())) == sum(map(len, revisions.values()))
