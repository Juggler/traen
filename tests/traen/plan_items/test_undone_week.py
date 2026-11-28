"""An undone past week, and weeks that change places (package 4, fix round 1: code 4 and 8).

The undo of an import batch withdraws a past week, whose key no other item can take. One route
corrects it: an update of that withdrawn ``after_the_fact`` week to corrected content, still flagged
and unstamped. Nothing else thaws. Invented text only.
"""

from __future__ import annotations

import pytest
import time_machine

from tests.traen.plan_items.examples import I1, MINIMAL
from tests.traen.plan_items.item_writes import CLOCK, create, item_row, new, put, refused, revisions
from tests.traen.plan_items.seed import seed_item
from traen.analytics import plan_measures as pm
from traen.coach.items.undo import revert_item, undo_item_write
from traen.coach.items.write import PlanItemsRefused
from traen.db.session import session_scope
from traen.plan.items_read import item_token_for

PAST = {**MINIMAL["week"], "week": "2026-W40", "after_the_fact": True}
CORRECTED = {**PAST, "intent": "the corrected intent", "role": "unload"}


def _undo(engine, write_id: str):
    with time_machine.travel(CLOCK, tick=False):
        return undo_item_write(engine, write_id, author="mcp", reason="undo", stamp_measures=pm.stamp)


def _token(engine, item_id: str) -> str:
    with session_scope(engine) as s:
        return item_token_for(s, item_id)


def _undone(engine, content: dict) -> tuple[str, str]:
    batch = put(engine, new(content))
    item_id = batch.items[0].id
    assert _undo(engine, batch.write_id).items[0].status == "withdrawn"
    return item_id, _token(engine, item_id)


def test_undo_then_correct_then_rewrite(engine):
    week, token = _undone(engine, PAST)
    refused(engine, new(CORRECTED), code="STALE_ITEM")  # its key is held
    corrected = put(engine, ({**CORRECTED, "id": week}, token))
    assert corrected.items[0].status == "updated" and corrected.items[0].measures is None
    row, revision = item_row(engine, week), revisions(engine, week)[-1]
    assert (row.status, row.content["intent"], row.content["after_the_fact"]) == ("set", "the corrected intent", True)
    assert revision.measures is None
    # Written again as it stands it is no second item and no second revision.
    assert put(engine, new(CORRECTED)).items[0].status == "existing"
    # And it is frozen again.
    refused(engine, ({**CORRECTED, "id": week, "intent": "again"}, _token(engine, week)), code="FROZEN_PAST")


@pytest.mark.parametrize("change", [
    {"week": "2026-W41"},
    {"status": "withdrawn", "intent": "edited while withdrawn"},
], ids=["another-week", "still-withdrawn"])
def test_no_other_change_to_an_undone_week_thaws(engine, change):
    week, token = _undone(engine, PAST)
    refused(engine, ({**CORRECTED, **change, "id": week}, token), code="FROZEN_PAST")


def test_an_undone_week_keeps_its_flag(engine):
    week, token = _undone(engine, PAST)
    refused(engine, ({**CORRECTED, "id": week, "after_the_fact": False}, token), code="FORMAT")


def test_a_past_week_withdrawn_without_the_flag_stays_frozen(engine):
    with session_scope(engine) as s:
        seed_item(s, I1, {**MINIMAL["week"], "week": "2026-W40", "status": "withdrawn"})
    content = {**MINIMAL["week"], "week": "2026-W40", "id": I1}
    refused(engine, (content, _token(engine, I1)), code="FROZEN_PAST")


def test_an_undone_past_phase_stays_frozen(engine):
    content = {**MINIMAL["phase"], "starts_on": "2026-09-28", "ends_on": "2026-10-25", "after_the_fact": True}
    phase, token = _undone(engine, content)
    refused(engine, ({**content, "id": phase, "purpose": "corrected"}, token), code="FROZEN_PAST")


def test_a_revert_does_not_thaw_an_undone_week(engine):
    week, _token_ = _undone(engine, PAST)
    with time_machine.travel(CLOCK, tick=False), pytest.raises(PlanItemsRefused) as caught:
        revert_item(engine, week, 1, author="mcp", reason="back", stamp_measures=pm.stamp)
    assert caught.value.code == "FROZEN_PAST"


def test_the_undo_of_a_correction_stays_refused(engine):
    week, token = _undone(engine, PAST)
    corrected = put(engine, ({**CORRECTED, "id": week}, token))
    with pytest.raises(PlanItemsRefused) as caught:
        _undo(engine, corrected.write_id)
    assert caught.value.code == "FROZEN_PAST"


def _two_weeks(engine):
    first = {**MINIMAL["week"], "week": "2026-W49", "intent": "first"}
    second = {**MINIMAL["week"], "week": "2026-W50", "intent": "second"}
    return (first, *create(engine, first)), (second, *create(engine, second))


def test_two_weeks_that_swap_in_one_call_are_format(engine):
    (first, a, at), (second, b, bt) = _two_weeks(engine)
    message = refused(engine, ({**first, "id": a, "week": "2026-W50"}, at),
                       ({**second, "id": b, "week": "2026-W49"}, bt), code="FORMAT")
    assert "2026-W50" in message


def test_a_week_taken_in_the_call_that_frees_it_is_format(engine):
    (first, a, at), (second, b, bt) = _two_weeks(engine)
    refused(engine, ({**first, "id": a, "week": "2026-W50"}, at), ({**second, "id": b, "week": "2026-W51"}, bt),
             code="FORMAT")
    refused(engine, new({**first, "intent": "new"}), ({**first, "id": a, "week": "2026-W52"}, at), code="FORMAT")
    # In a call of its own first, it lands.
    assert put(engine, ({**second, "id": b, "week": "2026-W51"}, bt)).items[0].status == "updated"
    assert put(engine, ({**first, "id": a, "week": "2026-W50"}, at)).items[0].status == "updated"
