"""``plan_items`` by kind is paged, and an id a plan tool takes is bounded (package 4, fix round 1).

A page holds enough for an import's 78 rules in one call; past it the read names the next page and
never drops an item silently. Invented text only.
"""

from __future__ import annotations

import pytest

from tests.traen.app.plan_tool_calls import SUBJECT, brief, ok, provision_two, refused
from tests.traen.plan_items.examples import MINIMAL
from tests.traen.plan_items.seed import seed_item
from traen.db.context import use_athlete
from traen.db.session import open_session
from traen.db.tenancy import provision_user


@pytest.fixture(autouse=True)
def _athletes():
    provision_two()


def _seed(kind: str, count: int, **fields) -> list[str]:
    ids = [f"i_{kind[:2]}{n:010d}" for n in range(count)]
    with use_athlete(provision_user(SUBJECT)), open_session() as s:
        for item_id in ids:
            seed_item(s, item_id, {**MINIMAL[kind], **fields})
        s.commit()
    return ids


def test_78_rules_come_in_one_call():
    _seed("rule", 78)
    out = ok("plan_items", {"kind": "rule"})
    assert len(out["items"]) == 78 and "next" not in out


def test_a_kind_past_one_page_names_the_next():
    ids = _seed("note", 205)
    read, after, pages = [], None, 0
    while True:
        out = ok("plan_items", {"kind": "note", **({"after": after} if after else {})})
        read += [item["id"] for item in out["items"]]
        pages += 1
        after = out.get("next")
        if after is None:
            break
    assert pages == 3 and read == sorted(ids)


def test_exactly_one_page_names_no_next():
    _seed("note", 100, status="closed")
    out = ok("plan_items", {"kind": "note", "status": "closed"})
    assert len(out["items"]) == 100 and "next" not in out


LONG = "i_" + "a" * 200


@pytest.mark.parametrize("tool, args", [
    ("plan_items", {"ids": [LONG]}),
    ("plan_items", {"kind": "note", "after": LONG}),
    ("put_plan_items", {"items": [], "reason": "made up", "confirm": [LONG]}),
    ("plan_history", {"session_id": LONG}),
    ("plan_history", {"item_id": LONG}),
    ("plan_revert", {"session_id": LONG, "to_revision": 1, "reason": "made up"}),
    ("plan_revert", {"item_id": LONG, "to_revision": 1, "reason": "made up"}),
    ("plan_revert", {"write_id": LONG, "reason": "made up"}),
], ids=["read", "after", "confirm", "history", "history-item", "revert", "revert-item", "undo"])
def test_an_id_past_its_cap_is_refused(tool, args):
    if tool == "put_plan_items":
        args = {**args, "brief": brief()}
    said = refused(tool, args)
    assert "80 characters" in said and LONG not in said


@pytest.mark.parametrize("tool, args", [
    ("plan_items", {"ids": ["i_\x00"]}),
    ("plan_items", {"kind": "note", "status": "op\x00en"}),
    ("plan_history", {"item_id": "i_\x00"}),
    ("plan_revert", {"item_id": "i_\x00", "to_revision": 1, "reason": "made up"}),
], ids=["read", "status", "history", "revert"])
def test_an_unstorable_id_is_refused_before_the_database(tool, args):
    said = refused(tool, args)
    assert "cannot be stored" in said
