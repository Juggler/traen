"""``plan_history`` and ``plan_revert`` over both trails, and an item id in a session write's reason
(package 4, A.4 and A.5).

A write id is resolved to the session or the item trail. Another athlete's ids and write ids read
as ids that name nothing, in the same words. Invented text only.
"""

from __future__ import annotations

import datetime as dt

import pytest
import yaml
from sqlalchemy import select

from tests.traen.app.plan_tool_calls import (
    NOTE,
    OTHER,
    SUBJECT,
    future_week,
    item,
    new_note,
    ok,
    provision_two,
    put_items,
    put_session,
    recorded,
    refused,
    session_item,
    state,
)
from tests.traen.plan_brief_token import current_brief
from tests.traen.plan_items.examples import MINIMAL
from traen.db.coach_models import PlanRevision
from traen.db.context import use_athlete
from traen.db.session import open_session
from traen.db.tenancy import provision_user

NOBODY, NO_WRITE = "i_zzzzzzzzzzzz", "w_zzzzzzzzzzzzzzzz"


@pytest.fixture(autouse=True)
def _athletes():
    provision_two()


# ── A.4: history ─────────────────────────────────────────────────────────────


def test_plan_history_reads_an_items_revisions_oldest_first():
    note, token, first = new_note()
    second = put_items(item({**NOTE, "id": note, "status": "closed"}, token), reason="closed it")
    out = ok("plan_history", {"item_id": note})
    assert (out["item_id"], out["kind"]) == (note, "note")
    one, two = out["revisions"]
    assert set(one) == {"revision", "status", "author", "reason", "ts", "write_id"}
    assert [(r["revision"], r["status"], r["author"], r["reason"], r["write_id"]) for r in (one, two)] == [
        (1, "open", "mcp", "made-up reason", first), (2, "closed", "mcp", "closed it", second["write_id"]),
    ]
    assert one["ts"] <= two["ts"] and dt.datetime.fromisoformat(one["ts"]).utcoffset() == dt.timedelta(0)


def test_plan_history_reads_a_weeks_item_by_its_iso_week():
    week = future_week()
    written = put_items(item({**MINIMAL["week"], "week": week}))
    out = ok("plan_history", {"iso_week": week})
    assert (out["iso_week"], out["item_id"], out["kind"]) == (week, written["items"][0]["id"], "week")
    assert [r["write_id"] for r in out["revisions"]] == [written["write_id"]]


def test_plan_history_still_reads_a_session():
    written = put_session()
    sid = written["sessions"][0]["session_id"]
    out = ok("plan_history", {"session_id": sid})
    assert out["session_id"] == sid and [r["write_id"] for r in out["revisions"]] == [written["write_id"]]


@pytest.mark.parametrize("args", [
    {}, {"session_id": "s_aaaaaaaaaa", "item_id": "i_aaaaaaaaaaaa"},
    {"item_id": "i_aaaaaaaaaaaa", "iso_week": "2026-W49"}, {"session_id": "s_aaaaaaaaaa", "iso_week": "2026-W49"},
], ids=["none", "session-item", "item-week", "session-week"])
def test_plan_history_takes_exactly_one(args):
    assert "exactly one of session_id, item_id or iso_week" in refused("plan_history", args)
    assert [row.outcome for row in recorded("plan_history")] == ["refused"]


def test_another_athletes_ids_are_unknown_to_plan_history():
    note, _token, _write = new_note(subject=OTHER)
    sid = put_session(subject=OTHER)["sessions"][0]["session_id"]
    week = future_week()
    put_items(item({**MINIMAL["week"], "week": week}), subject=OTHER)

    assert refused("plan_history", {"item_id": note}).replace(note, NOBODY) == refused(
        "plan_history", {"item_id": NOBODY})
    assert "no revisions recorded for session" in refused("plan_history", {"session_id": sid})
    assert f"no week item for {week}" in refused("plan_history", {"iso_week": week})


def test_plan_items_of_another_athlete_are_not_found():
    note, _token, _write = new_note(subject=OTHER)
    assert ok("plan_items", {"ids": [note]}) == {"items": []}
    assert ok("plan_items", {"kind": "note"}) == {"items": []}


# ── A.4: revert and undo, routed by the id ───────────────────────────────────


def test_plan_revert_restores_an_items_revision_and_a_repeat_changes_nothing():
    note, token, _write = new_note()
    put_items(item({**NOTE, "id": note, "text": "second made-up text"}, token))
    out = ok("plan_revert", {"item_id": note, "to_revision": 1, "reason": "back"})
    # No token: one comes from a full read alone (plan_items), and the revert is not gated.
    assert set(out) == {"item_id", "to_revision", "changed", "write_id"} and out["changed"] is True
    (now,) = ok("plan_items", {"ids": [note]})["items"]
    assert yaml.safe_load(now["item_yaml"])["text"] == NOTE["text"]
    again = ok("plan_revert", {"item_id": note, "to_revision": 1, "reason": "back"})
    assert again == {"item_id": note, "to_revision": 1, "changed": False}


def test_a_write_id_goes_to_the_trail_that_holds_it():
    note, _token, item_write = new_note()
    session = put_session()

    undone = ok("plan_revert", {"write_id": item_write, "reason": "not that"})
    assert undone["items"] == [{"id": note, "status": "withdrawn"}]
    assert set(undone) == {"undid", "write_id", "changed", "items"}  # no token and no stamp
    assert (undone["undid"], undone["changed"]) == (item_write, True)
    again = ok("plan_revert", {"write_id": item_write, "reason": "not that"})
    assert again == {"undid": item_write, "write_id": undone["write_id"], "changed": False}

    back = ok("plan_revert", {"write_id": session["write_id"], "reason": "not that either"})
    assert [o["status"] for o in back["sessions"]] == ["removed"] and "items" not in back


@pytest.mark.parametrize("args", [
    {}, {"session_id": "s_aaaaaaaaaa"}, {"item_id": "i_aaaaaaaaaaaa"}, {"to_revision": 1},
    {"session_id": "s_aaaaaaaaaa", "item_id": "i_aaaaaaaaaaaa", "to_revision": 1},
    {"write_id": "w_aaaaaaaaaaaaaaaa", "item_id": "i_aaaaaaaaaaaa"},
    {"write_id": "w_aaaaaaaaaaaaaaaa", "to_revision": 1},
], ids=["none", "session-only", "item-only", "revision-only", "both-ids", "write-item", "write-revision"])
def test_plan_revert_takes_one_form(args):
    before = state()
    text = refused("plan_revert", {**args, "reason": "which"})
    assert "plan_revert takes either" in text and "item_id" in text and text.endswith("Nothing was written.")
    assert state() == before


def test_an_items_revert_refusal_names_its_code():
    note, _token, _write = new_note()
    text = refused("plan_revert", {"item_id": note, "to_revision": 7, "reason": "back"})
    assert text.startswith("ERROR: UNKNOWN_ID: ") and text.endswith("Nothing was written.")
    assert [row.outcome for row in recorded("plan_revert")] == ["refused"]


def test_another_athletes_item_and_write_ids_are_unknown_to_plan_revert():
    note, _token, write = new_note(subject=OTHER)
    session_write = put_session(subject=OTHER)["write_id"]
    before, theirs = state(), state(OTHER)
    assert refused("plan_revert", {"item_id": note, "to_revision": 1, "reason": "x"}).replace(note, NOBODY) == (
        refused("plan_revert", {"item_id": NOBODY, "to_revision": 1, "reason": "x"}))
    unknown = refused("plan_revert", {"write_id": NO_WRITE, "reason": "x"})
    assert "put_plan_items" in unknown
    for other_write in (write, session_write):
        assert refused("plan_revert", {"write_id": other_write, "reason": "x"}).replace(
            other_write, NO_WRITE) == unknown
    assert (state(), state(OTHER)) == (before, theirs)


# ── A.5: an item id in a session write's reason ──────────────────────────────


def _links(session_id: str) -> list:
    with use_athlete(provision_user(SUBJECT)), open_session() as s:
        return s.execute(select(PlanRevision.reason_links).where(PlanRevision.entity_id == session_id)
                         .order_by(PlanRevision.id)).scalars().all()


def test_an_item_id_in_a_session_reason_is_kept_as_a_link_in_the_order_named():
    note, _token, _write = new_note()
    sid = put_session()["sessions"][0]["session_id"]
    second = put_session("Second run", reason=f"as {note} says, beside {sid}")["sessions"][0]["session_id"]
    assert _links(second)[-1] == [{"kind": "item", "id": note}, {"kind": "session", "id": sid}]

    # The two other session writes check and link alike: a revert and an undo.
    current = ok("plan_session", {"session_id": sid})
    ok("put_sessions", {
        "items": [{"session_yaml": current["session_yaml"].replace("32.0", "30.0"),
                   "base_revision": current["base_revision"]}],
        "brief": current_brief(SUBJECT), "reason": "shorter",
    })
    reverted = ok("plan_revert", {"session_id": sid, "to_revision": 1, "reason": f"back, as {note} says"})
    assert _links(sid)[-1] == [{"kind": "item", "id": note}]
    ok("plan_revert", {"write_id": reverted["write_id"], "reason": f"again, as {note} says"})
    assert _links(sid)[-1] == [{"kind": "item", "id": note}]


@pytest.mark.parametrize("whose", ["nobody", "another athlete"])
def test_an_unknown_item_id_in_a_session_reason_refuses_every_session_write(whose):
    named = NOBODY if whose == "nobody" else new_note(subject=OTHER)[0]
    written = put_session()
    sid = written["sessions"][0]["session_id"]
    before = state()
    for name, args in (
        ("put_sessions", {"items": [session_item("Second run")], "brief": current_brief(SUBJECT)}),
        ("plan_revert", {"session_id": sid, "to_revision": 1}),
        ("plan_revert", {"write_id": written["write_id"]}),
    ):
        text = refused(name, {**args, "reason": f"as {named} says"})
        assert f"{name} refused: the reason names {named}" in text and "not an item of this plan" in text
        assert text.endswith("Nothing was written.")
    assert state() == before
