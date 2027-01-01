"""Item history (package 2, PR 5): undo one write whole, restore one item's earlier revision.

An undo withdraws what the write created and restores what it changed, as a write of its own whose
revisions carry ``reverts_write_id``; it is refused, nothing written, when an item changed since, and
a repeat answers the undo in force. Against the frozen and sealed rules: withdrawing what the undone
write created is always allowed; restoring a changed past week is refused; undoing the write that
closed a hypothesis reopens it, which ``revert_item`` never does; a retired kind (a gate) is never
written again. Made-up content only.
"""

from __future__ import annotations

import datetime as dt

import pytest
import time_machine
from sqlalchemy import select

from tests.traen.plan_items.examples import MINIMAL, STORED_GATE
from tests.traen.plan_items.item_writes import CLOCK, create, item_row, new, put, revisions, state
from tests.traen.plan_items.seed import seed_gate, seed_item, seed_stored
from traen.analytics import plan_measures as pm
from traen.coach.items.undo import revert_item, undo_item_write
from traen.coach.items.write import PlanItemsRefused
from traen.db.context import use_athlete
from traen.db.plan_item_models import PlanItem, PlanItemRevision
from traen.db.session import session_scope
from traen.db.tenancy import provision_user
from traen.plan.revision import item_token

OTHER = "github|plan-items-undo-other"


def _undo(engine, write_id: str, *, clock=CLOCK, reason: str = "made-up undo"):
    with time_machine.travel(clock, tick=False):
        return undo_item_write(engine, write_id, author="mcp", reason=reason, stamp_measures=pm.stamp)


def _revert(engine, item_id: str, revision: int, *, clock=CLOCK, reason: str = "made-up revert"):
    with time_machine.travel(clock, tick=False):
        return revert_item(engine, item_id, revision, author="mcp", reason=reason, stamp_measures=pm.stamp)


def _refused(engine, call, *, code: str) -> str:
    before = state(engine)
    with pytest.raises(PlanItemsRefused) as caught:
        call()
    assert caught.value.code == code, caught.value.message
    assert caught.value.message.endswith("Nothing was written.")
    assert state(engine) == before
    return caught.value.message


def _contents(engine, ids):
    with session_scope(engine) as s:
        return {row.id: dict(row.content) for row in s.execute(select(PlanItem).where(PlanItem.id.in_(ids))).scalars()}


def test_undo_withdraws_what_the_write_created_and_restores_what_it_changed(engine):
    """Test 5's C3: one write creates 2 items and changes 3; the undo puts the 3 back byte for byte,
    withdraws the 2, cuts one revision per item with ``reverts_write_id``; a repeat writes nothing."""
    goal_id, goal_token = create(engine, MINIMAL["goal"])
    note_id, note_token = create(engine, MINIMAL["note"])
    ask_id, ask_token = create(engine, MINIMAL["ask"])
    changed = [goal_id, note_id, ask_id]
    earlier = _contents(engine, changed)
    write = put(
        engine,
        ({**MINIMAL["goal"], "id": goal_id, "target": "under 39 min"}, goal_token),
        ({**MINIMAL["note"], "id": note_id, "status": "closed"}, note_token),
        ({**MINIMAL["ask"], "id": ask_id, "status": "answered", "answer": "fine"}, ask_token),
        new(MINIMAL["week"]), new(MINIMAL["fact"]),
    )
    created = [o.id for o in write.items if o.status == "created"]
    assert len(created) == 2

    undo = _undo(engine, write.write_id)
    assert undo.changed and undo.write_id != write.write_id
    assert _contents(engine, changed) == earlier  # byte for byte
    for item_id in created:
        row = item_row(engine, item_id)
        assert row.status == "withdrawn" and not row.is_open
    for item_id in changed + created:
        revs = revisions(engine, item_id)
        assert [r.reverts_write_id for r in revs].count(write.write_id) == 1
        assert revs[-1].write_id == undo.write_id
    assert {o.status for o in undo.items} == {"restored", "withdrawn"}

    before = state(engine)
    again = _undo(engine, write.write_id)
    assert not again.changed and again.write_id == undo.write_id
    assert state(engine) == before


def test_moving_an_old_rule_to_the_athletes_own_profile_can_be_taken_back(engine):
    """A rule the athlete set for themselves is written as a rule no more (``WRONG_KIND``), and one stored before that
    stands again all the same when the write that moved it is undone."""
    rule = {**MINIMAL["rule"], "set_by": "athlete"}
    with session_scope(engine) as s:
        seed_item(s, "i_ownrule00001", rule)
    move = put(engine, new({"kind": "profile", "status": "standing", "profile_type": "limit", "title": "No hills"}),
               ({**rule, "id": "i_ownrule00001", "status": "superseded"}, item_token("i_ownrule00001", 1)))
    (entry,) = [o.id for o in move.items if o.status == "created"]
    assert (item_row(engine, "i_ownrule00001").is_open, item_row(engine, entry).is_open) == (False, True)
    _undo(engine, move.write_id)
    row = item_row(engine, "i_ownrule00001")
    assert (row.status, row.is_open, row.content["limit"]) == ("in_force", True, rule["limit"])
    assert item_row(engine, entry).status == "withdrawn"


def test_undo_is_refused_when_an_item_changed_since(engine):
    goal_id, token = create(engine, MINIMAL["goal"])
    write = put(engine, ({**MINIMAL["goal"], "id": goal_id, "target": "under 39 min"}, token), new(MINIMAL["note"]))
    later = put(engine, ({**MINIMAL["goal"], "id": goal_id, "target": "under 38 min"}, write.items[0].base_revision))
    message = _refused(engine, lambda: _undo(engine, write.write_id), code="STALE_ITEM")
    assert goal_id in message and later.write_id in message
    # Undo the newer write first; then the first undoes.
    _undo(engine, later.write_id)
    assert _undo(engine, write.write_id).changed


def test_undoing_an_undo_puts_the_write_back(engine):
    write = put(engine, new(MINIMAL["note"]))
    note_id = write.items[0].id
    undo = _undo(engine, write.write_id)
    assert item_row(engine, note_id).status == "withdrawn"
    redo = _undo(engine, undo.write_id)
    assert redo.changed and item_row(engine, note_id).status == "open"
    # The first write is no longer undone: undoing it again is an ordinary undo.
    assert _undo(engine, write.write_id).changed and item_row(engine, note_id).status == "withdrawn"


def test_withdrawing_what_the_undone_write_created_is_allowed_whatever_its_date(engine):
    """An import batch of after-the-fact items: a past week and an ended phase, withdrawn whole."""
    batch = put(engine, new({**MINIMAL["week"], "week": "2026-W40", "after_the_fact": True}),
                 new({**MINIMAL["phase"], "starts_on": "2026-09-28", "ends_on": "2026-10-11", "after_the_fact": True}))
    undo = _undo(engine, batch.write_id)
    assert undo.changed and {o.status for o in undo.items} == {"withdrawn"}


def test_restoring_a_changed_week_once_past_is_refused(engine):
    week_id, token = create(engine, MINIMAL["week"])
    write = put(engine, ({**MINIMAL["week"], "id": week_id, "intent": "changed"}, token))
    two_weeks_later = CLOCK + dt.timedelta(days=14)
    _refused(engine, lambda: _undo(engine, write.write_id, clock=two_weeks_later), code="FROZEN_PAST")
    _refused(engine, lambda: _revert(engine, week_id, 1, clock=two_weeks_later), code="FROZEN_PAST")


def test_undoing_the_write_that_closed_a_hypothesis_reopens_it_and_a_revert_never_does(engine):
    hypothesis_id, token = create(engine, MINIMAL["hypothesis"])
    close = put(engine, ({**MINIMAL["hypothesis"], "id": hypothesis_id, "status": "refuted",
                           "outcome": "made-up outcome"}, token))
    _refused(engine, lambda: _revert(engine, hypothesis_id, 1), code="VERDICT_REWRITTEN")
    undo = _undo(engine, close.write_id)
    row = item_row(engine, hypothesis_id)
    assert (row.status, row.is_open, row.content["outcome"]) == ("open", True, None)
    revs = revisions(engine, hypothesis_id)
    assert [r.content["status"] for r in revs] == ["open", "refuted", "open"]  # both stay in history
    assert revs[-1].reverts_write_id == close.write_id and undo.changed


def test_a_gate_is_never_written_again_by_an_undo_or_a_revert(engine):
    """The gate kind is retired (WORKLOG D260): a write that touched a stored gate is not undone whole,
    and no revision of a gate is restored; nothing is written."""
    with session_scope(engine) as s:
        write_id = seed_gate(s, "i_gatestored01", STORED_GATE)
    before = state(engine)
    assert "the gate kind is retired" in _refused(engine, lambda: _undo(engine, write_id), code="FORMAT")
    assert "the gate kind is retired" in _refused(engine, lambda: _revert(engine, "i_gatestored01", 1),
                                                  code="FORMAT")
    assert state(engine) == before


def test_a_revision_with_a_dropped_value_is_refused_by_the_fields_that_fail(engine):
    """A rule revision written before WORKLOG D259 says ``set_by: planner``: restoring it is refused, and the
    refusal names the field (never its text), so the caller writes the rule as it should read now."""
    rule_id, token = create(engine, MINIMAL["rule"])
    put(engine, ({**MINIMAL["rule"], "id": rule_id, "limit": "made-up new limit"}, token))
    with session_scope(engine) as s:
        first = s.execute(select(PlanItemRevision).where(PlanItemRevision.item_id == rule_id,
                                                         PlanItemRevision.revision == 1)).scalar_one()
        first.content = {**first.content, "set_by": "planner"}
    before = state(engine)
    said = _refused(engine, lambda: _revert(engine, rule_id, 1), code="FORMAT")
    assert "no longer reads as its format (fields: set_by)" in said and "planner" not in said
    assert state(engine) == before


def test_revert_restores_an_earlier_revision_as_a_new_one(engine):
    goal_id, token = create(engine, MINIMAL["goal"])
    put(engine, ({**MINIMAL["goal"], "id": goal_id, "target": "under 39 min"}, token))
    result = _revert(engine, goal_id, 1)
    assert result.changed and result.base_revision == f"i:{goal_id}@3"
    revs = revisions(engine, goal_id)
    assert revs[-1].content == revs[0].content and revs[-1].reverts_write_id is None
    assert not _revert(engine, goal_id, 1).changed  # already holds it
    _refused(engine, lambda: _revert(engine, goal_id, 9), code="UNKNOWN_ID")
    _refused(engine, lambda: _revert(engine, "i_zzzzzzzzzzzz", 1), code="UNKNOWN_ID")


def test_an_unknown_write_is_refused(engine):
    _refused(engine, lambda: _undo(engine, "w_zzzzzzzzzzzzzzzz"), code="UNKNOWN_ID")
    _refused(engine, lambda: _undo(engine, "not-a-write"), code="UNKNOWN_ID")


def test_undoing_an_undo_brings_back_exactly_what_the_write_landed_whatever_its_date(engine):
    """The third exemption (WORKLOG D136): an import batch (a past week, a fact, a review, a hypothesis
    created closed) undone by mistake comes back whole when the undo is undone, even weeks later, since
    it restores exactly the state the original write landed. Anything else of a past week stays
    frozen."""
    batch = put(engine, new({**MINIMAL["week"], "week": "2026-W46", "after_the_fact": True}),
                 new(MINIMAL["fact"]), new(MINIMAL["review"]),
                 new({**MINIMAL["hypothesis"], "status": "supported", "outcome": "made-up"}))
    landed = _contents(engine, [o.id for o in batch.items])
    undo = _undo(engine, batch.write_id)
    assert {item_row(engine, o.id).status for o in batch.items} == {"withdrawn"}
    later = CLOCK + dt.timedelta(days=21)
    redo = _undo(engine, undo.write_id, clock=later)
    assert redo.changed and _contents(engine, [o.id for o in batch.items]) == landed
    week_id = batch.items[0].id
    past_week = {**MINIMAL["week"], "id": week_id, "week": "2026-W46", "after_the_fact": True, "intent": "x"}
    _refused(engine, lambda: put(engine, (past_week, f"i:{week_id}@3"), clock=later), code="FROZEN_PAST")


def test_a_chain_of_undos_past_its_cap_is_refused(engine, monkeypatch):
    from traen.coach.items import undo as undo_module

    write = put(engine, new(MINIMAL["note"]))
    first = _undo(engine, write.write_id)
    _undo(engine, first.write_id)  # the note is back: the first undo has an undo in force
    monkeypatch.setattr(undo_module, "UNDO_CHAIN_MAX", 0)
    message = _refused(engine, lambda: _undo(engine, first.write_id), code="UNDO_CHAIN")
    assert "chain of more than 0 undos" in message


def test_a_chain_of_redos_is_followed_to_its_cap_and_refused_past_it(engine, monkeypatch):
    """A redo's chain is walked down (``_was_exempt``) as far as an undo's is walked up (``undo_in_force``): a
    chain of ``UNDO_CHAIN_MAX`` undos is followed, one undo more is refused."""
    from traen.coach.items import undo as undo_module

    monkeypatch.setattr(undo_module, "UNDO_CHAIN_MAX", 2)
    write = put(engine, new(MINIMAL["note"]))
    first = _undo(engine, write.write_id)
    second = _undo(engine, first.write_id)  # its chain: one undo
    third = _undo(engine, second.write_id)  # two
    assert third.changed
    message = _refused(engine, lambda: _undo(engine, third.write_id), code="UNDO_CHAIN")  # three
    assert "chain of more than 2 undos" in message


#: A week as it was stored before its format gained the fields it has now (``after_the_fact`` among them).
OLD_SHAPE_WEEK = {"kind": "week", "status": "set", "week": "2026-W48", "role": "hold", "intent": "keep the long run"}


def test_a_field_the_format_gained_since_is_no_change_since(engine):
    """The undo compares stored content as its format reads it now, as the write does: a confirm that re-lands an
    item stored before its format gained a field changes nothing, so the write that created it still undoes."""
    with session_scope(engine) as s:
        created = seed_stored(s, "i_oldshape0001", OLD_SHAPE_WEEK, is_open=True)
    put(engine, confirm=["i_oldshape0001"])
    assert _undo(engine, created).changed and item_row(engine, "i_oldshape0001").status == "withdrawn"


def test_a_redo_of_a_create_stored_in_an_older_shape_stays_exempt_once_past(engine):
    """The redo's chain is compared as the format reads it now: the create stored before its format gained a field
    is what the redo brought back, so undoing that redo once the week is past is still the create's withdrawal."""
    with session_scope(engine) as s:
        created = seed_stored(s, "i_oldshape0002", OLD_SHAPE_WEEK, is_open=True)
    first = _undo(engine, created)
    redo = _undo(engine, first.write_id)
    again = _undo(engine, redo.write_id, clock=dt.datetime(2026, 12, 2, 12, tzinfo=dt.UTC))
    assert again.changed and item_row(engine, "i_oldshape0002").status == "withdrawn"


def test_a_revert_of_an_id_not_shaped_as_an_items_reads_nothing(engine):
    """The id's shape is checked before the transaction, as an undo's write id is: no lock, no query."""
    with pytest.raises(PlanItemsRefused) as caught:
        revert_item(None, "s_zzzzzzzzzz", 1, author="mcp", reason="made-up revert", stamp_measures=pm.stamp)
    assert caught.value.code == "UNKNOWN_ID"


def test_undo_and_revert_reasons_are_capped_and_a_bad_write_id_is_not_echoed(engine):
    from traen.schemas.plan_items import REASON_MAX_CHARS

    write = put(engine, new(MINIMAL["note"]))
    _refused(engine, lambda: _undo(engine, write.write_id, reason="r" * (REASON_MAX_CHARS + 1)), code="FORMAT")
    _refused(engine, lambda: _revert(engine, write.items[0].id, 1, reason="r" * (REASON_MAX_CHARS + 1)),
             code="FORMAT")
    assert "z" * 41 not in _refused(engine, lambda: _undo(engine, "z" * 200), code="UNKNOWN_ID")
    assert "z" * 41 not in _refused(engine, lambda: _revert(engine, "z" * 200, 1), code="UNKNOWN_ID")


def test_an_undo_is_checked_against_the_state_after_it_lands(engine):
    """A write that swaps two phases' dates lands (the state after the call has no overlap), and so
    does its undo: each restore is judged with the other's, never against the stored state alone."""
    first, first_token = create(engine, MINIMAL["phase"])
    second, second_token = create(engine, {**MINIMAL["phase"], "title": "Build", "starts_on": "2026-12-21",
                                            "ends_on": "2027-01-03"})
    swap = put(engine,
                ({**MINIMAL["phase"], "id": first, "starts_on": "2026-12-21", "ends_on": "2027-01-03"}, first_token),
                ({**MINIMAL["phase"], "id": second, "title": "Build"}, second_token))
    assert swap.write_id
    assert _undo(engine, swap.write_id).changed
    assert item_row(engine, first).content["starts_on"] == "2026-11-23"


def test_another_athletes_write_and_item_are_unknown(engine):
    with use_athlete(provision_user(OTHER)):
        theirs = put(engine, new(MINIMAL["goal"]))
        their_goal = theirs.items[0].id
        put(engine, ({**MINIMAL["goal"], "id": their_goal, "target": "x"}, theirs.items[0].base_revision))
        their_state = state(engine)
    _refused(engine, lambda: _undo(engine, theirs.write_id), code="UNKNOWN_ID")
    _refused(engine, lambda: _revert(engine, their_goal, 1), code="UNKNOWN_ID")
    with use_athlete(provision_user(OTHER)):
        assert state(engine) == their_state


@pytest.mark.parametrize("content, field, past", [
    ({**MINIMAL["week"], "week": "2026-W49"}, "intent", dt.datetime(2026, 12, 8, 12, tzinfo=dt.UTC)),
    ({**MINIMAL["phase"], "starts_on": "2026-11-30", "ends_on": "2026-12-13"}, "purpose",
     dt.datetime(2026, 12, 15, 12, tzinfo=dt.UTC)),
], ids=["week", "phase"])
def test_an_edit_undone_and_redone_once_past_meets_the_frozen_guard(engine, content, field, past):
    """The redo exemption is narrow: an undo of an edit was no exemption, so undoing that undo once the
    week (or phase) is past is refused like any change to the past."""
    item_id, token = create(engine, content)
    edit = put(engine, ({**content, "id": item_id, field: "edited"}, token))
    undo = _undo(engine, edit.write_id)
    assert undo.changed
    _refused(engine, lambda: _undo(engine, undo.write_id, clock=past), code="FROZEN_PAST")
    # Before it is past, the same redo is an ordinary undo.
    assert _undo(engine, undo.write_id).changed


def test_a_chain_of_redos_of_a_create_stays_exempt_once_past_and_of_an_edit_does_not(engine):
    """``_was_exempt`` follows the chain: a redo of a redo of a create's withdrawal is exempt all the
    way down; the same chain over an edit is not."""
    created = put(engine, new(MINIMAL["week"]))  # 2026-W48, current
    week_id = created.items[0].id
    first = _undo(engine, created.write_id)
    redo = _undo(engine, first.write_id)
    assert item_row(engine, week_id).status == "set"
    past = dt.datetime(2026, 12, 2, 12, tzinfo=dt.UTC)
    again = _undo(engine, redo.write_id, clock=past)
    assert again.changed and item_row(engine, week_id).status == "withdrawn"
    back = _undo(engine, again.write_id, clock=past)
    assert back.changed and item_row(engine, week_id).status == "set"

    edited_id, token = create(engine, {**MINIMAL["week"], "week": "2026-W49"})
    edit = put(engine, ({**MINIMAL["week"], "id": edited_id, "week": "2026-W49", "intent": "edited"}, token))
    undo_edit = _undo(engine, edit.write_id)
    redo_edit = _undo(engine, undo_edit.write_id)
    _refused(engine, lambda: _undo(engine, redo_edit.write_id, clock=dt.datetime(2026, 12, 8, 12, tzinfo=dt.UTC)),
             code="FROZEN_PAST")


def test_undoing_a_redo_of_a_reopened_hypothesis_reopens_it_again(engine):
    """W closes a hypothesis, U reopens it, R (undo of U) closes it again; undoing R reopens it again:
    every reopen by an undo is the reopen exemption, at any depth of the chain, so ``_was_exempt``
    needs no case for it (WORKLOG D136)."""
    hypothesis_id, token = create(engine, MINIMAL["hypothesis"])
    close = put(engine, ({**MINIMAL["hypothesis"], "id": hypothesis_id, "status": "refuted",
                           "outcome": "made-up outcome"}, token))
    reopen = _undo(engine, close.write_id)
    reclose = _undo(engine, reopen.write_id)
    assert item_row(engine, hypothesis_id).status == "refuted"
    assert _undo(engine, reclose.write_id).changed and item_row(engine, hypothesis_id).status == "open"
