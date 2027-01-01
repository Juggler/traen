"""The coach's page about the athlete (an open ``note`` with ``card``): one is open at a time, it is one page long, and
a note without it is as it was. Made-up content only."""

from __future__ import annotations

from tests.traen.plan_items.item_writes import item_row, new, put, refused
from traen.db.session import session_scope
from traen.plan.items_read import coach_page
from traen.schemas.plan_items import PAGE_MAX_CHARS

PAGE = {"kind": "note", "status": "open", "card": True, "title": "How to coach them", "text": "Wants the reason first."}
NOTE = {"kind": "note", "status": "open", "title": "Club key", "text": "With the caretaker."}


def _held(engine):
    with session_scope(engine) as s:
        return coach_page(s)


def test_one_page_is_open_and_the_refusal_names_it(engine):
    assert _held(engine) is None
    put(engine, new(NOTE), new(PAGE))
    page = _held(engine)
    assert page is not None and page.item.text == PAGE["text"]
    second = {**PAGE, "text": "Another."}
    assert page.id in refused(engine, new(second), code="STALE_ITEM", tool="plan_items")
    refused(engine, new(second), new({**second, "title": "Third"}), code="FORMAT")
    put(engine, new({**NOTE, "title": "Another note"}))  # a plain note is no page


def test_a_page_is_one_page_and_a_note_may_be_longer(engine):
    long = "x" * (PAGE_MAX_CHARS + 1)
    refused(engine, new({**PAGE, "text": long}), code="FORMAT")
    put(engine, new({**NOTE, "text": long}), new({**PAGE, "text": long[1:]}))


def test_a_note_without_it_says_nothing_of_it(engine):
    item = put(engine, new(NOTE)).items[0]
    assert item_row(engine, item.id).content["card"] is None
