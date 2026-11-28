"""The refusals both trails give for an id a reason names that is no id of this plan, word for
word, and the links each stores for the ids it knows (round 2 item 29c, G-6: one resolution
behind two wordings). Invented ids only."""

from __future__ import annotations

import pytest
import yaml

from tests.traen.plan_items.examples import MINIMAL
from tests.traen.plan_items.seed import seed_item
from tests.traen.plan_seed import seed_session
from traen.coach.items import write as item_write
from traen.coach.items.write import PlanItemsRefused
from traen.coach.write import PlanWriteError
from traen.coach.write.txn import reason_links
from traen.db.context import use_athlete
from traen.db.session import get_engine, session_scope
from traen.db.tenancy import provision_user, use_subject

SUBJECT = "github|reason-links-texts"
LIVE, NEW, ITEM = "s_rlink00001", "s_rlink00002", "i_rlink0000001"
UNKNOWN_S, UNKNOWN_S2, UNKNOWN_I, UNKNOWN_I2 = "s_zzzzzzzzzz", "s_yyyyyyyyyy", "i_zzzzzzzzzzzz", "i_yyyyyyyyyyyy"

_SESSION = {
    "id": LIVE, "day": "tue", "sport": "run", "title": "Easy run", "purpose": "easy",
    "prescription": {
        "description": "easy",
        "general_info": {"title": "Easy run", "purpose": "easy", "workout_type": "easy",
                         "estimated_duration_minutes": 40.0, "difficulty": 3},
        "session_structure": [{"type": "segment", "name": "Easy", "intent": "work", "activity": "run",
                               "prescription": {"mode": "time", "time_minutes": 40.0}}],
    },
}


@pytest.fixture
def athlete():
    aid = provision_user(SUBJECT)
    with use_subject(SUBJECT):
        seed_session(yaml.safe_dump(_SESSION, sort_keys=False), week="2026-W50")
    with use_athlete(aid), session_scope(get_engine()) as s:
        seed_item(s, ITEM, MINIMAL["note"])
    return aid


def _session_trail(aid, reason: str, creating=()):
    with use_athlete(aid), session_scope(get_engine()) as s:
        return reason_links(s, reason, verb="put_sessions", creating=creating)


def _item_trail(aid, reason: str):
    with use_athlete(aid), session_scope(get_engine()) as s:
        return item_write.reason_links(s, reason)


def test_the_links_both_trails_store_for_known_ids(athlete):
    reason = f"after {ITEM}, move {NEW} beside {LIVE}"
    assert _session_trail(athlete, reason, creating=[NEW]) == [
        {"kind": "item", "id": ITEM}, {"kind": "session", "id": NEW}, {"kind": "session", "id": LIVE}]
    assert _item_trail(athlete, f"see {LIVE} and {ITEM}") == [
        {"kind": "session", "id": LIVE}, {"kind": "item", "id": ITEM}]
    assert _session_trail(athlete, "no ids here") is None and _item_trail(athlete, "no ids here") is None


@pytest.mark.parametrize(("reason", "text"), [
    (f"see {UNKNOWN_S}", f"put_sessions refused: the reason names {UNKNOWN_S}, which is not a session of this plan "
     "(live, removed, or created by this call). Correct the id (plan_week lists the sessions) or leave it out of "
     "the reason. Nothing was written."),
    (f"see {UNKNOWN_S}, {LIVE} and {UNKNOWN_S2} after {UNKNOWN_I}",
     f"put_sessions refused: the reason names {UNKNOWN_S}, {UNKNOWN_S2}, which are not a session of this plan "
     "(live, removed, or created by this call). Correct the id (plan_week lists the sessions) or leave it out of "
     "the reason. Nothing was written."),
    (f"see {UNKNOWN_I}", f"put_sessions refused: the reason names {UNKNOWN_I}, which is not an item of this plan. "
     "Correct the id (plan_items lists the items) or leave it out of the reason. Nothing was written."),
    (f"see {UNKNOWN_I}, {ITEM} and {UNKNOWN_I2}",
     f"put_sessions refused: the reason names {UNKNOWN_I}, {UNKNOWN_I2}, which are not items of this plan. "
     "Correct the id (plan_items lists the items) or leave it out of the reason. Nothing was written."),
])
def test_the_session_trail_refuses_an_unknown_id_word_for_word(athlete, reason, text):
    with pytest.raises(PlanWriteError) as refused:
        _session_trail(athlete, reason)
    assert str(refused.value) == text


@pytest.mark.parametrize(("reason", "text"), [
    (f"see {UNKNOWN_S}", f"the call: the reason names {UNKNOWN_S}, which is no item or session of this plan."),
    (f"see {UNKNOWN_S}, {LIVE}, {ITEM} and {UNKNOWN_I}",
     f"the call: the reason names {UNKNOWN_I}, {UNKNOWN_S}, which are no item or session of this plan."),
])
def test_the_item_trail_refuses_an_unknown_id_word_for_word(athlete, reason, text):
    with pytest.raises(PlanItemsRefused) as refused:
        _item_trail(athlete, reason)
    assert refused.value.code == "UNKNOWN_ID"
    assert str(refused.value) == f"UNKNOWN_ID: {text} {item_write.REPAIRS['UNKNOWN_ID']} Nothing was written."
