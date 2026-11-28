"""What the two plan writes take in, and what their reads hand back (package 4, fix round 1).

YAML at both tool inputs holds no anchor, alias or merge key: a few hundred bytes of them expand
without bound. No string that Postgres cannot store (a NUL, a lone surrogate) reaches SQL, where the
server would log the words beside it. A value YAML cannot read as its tag is a named refusal. What a
tool hands out carries no alias and reads back as it was stored. Invented text only.
"""

from __future__ import annotations

import datetime as dt

import pytest
import yaml
from sqlalchemy import event

from tests.traen.app.plan_tool_calls import (
    MARKER,
    NOTE,
    SUBJECT,
    brief,
    item,
    ok,
    provision_two,
    refused,
    session_item,
    state,
)
from tests.traen.plan_items.examples import MINIMAL
from traen.app.tools import plan_store
from traen.coach.items.write import PlanItemsRefused, put_items
from traen.coach.write import PlanWriteError, dated_session
from traen.db.session import get_engine
from traen.plan import session_read
from traen.plan.file_io import PlanLoadError, yaml_load_text
from traen.schemas import plan_items as pi

NUL, SURROGATE = "\\u0000", "\\uD800"
HEAD = "kind: note\nstatus: open\ntitle: Shoes\n"


@pytest.fixture
def athletes():
    """The two made-up athletes, for a test that calls a tool; the YAML round trips need none."""
    provision_two()


def _put_item(text: str, **more) -> str:
    args = {"items": [{"item_yaml": text, "base_revision": "new"}], "brief": brief(), "reason": "made up", **more}
    return refused("put_plan_items", args)


def _put_session(text: str, **more) -> str:
    args = {"items": [{"session_yaml": text, "base_revision": "new"}], "brief": brief(), "reason": "made up", **more}
    return refused("put_sessions", args)


ALIASED = {
    "anchor": "text: &words made-up words\n",
    "alias": "text: &words made-up words\nabout: *words\n",
    "list-alias": "text: &words [a, b]\nabout: [*words, *words]\n",
    "merge": "<<: {text: made-up words}\n",
    "explicit-merge": "? !!merge x\n: {text: made-up words}\n",
}


@pytest.mark.parametrize("body", ALIASED.values(), ids=ALIASED.keys())
def test_an_item_with_an_anchor_alias_or_merge_key_is_format_and_writes_nothing(athletes, body):
    before = state()
    said = _put_item(HEAD + body)
    assert said.startswith("ERROR: FORMAT: ") and "anchors, aliases and merge keys" in said
    assert state() == before


@pytest.mark.parametrize("body", ALIASED.values(), ids=ALIASED.keys())
def test_a_session_with_an_anchor_alias_or_merge_key_is_refused_and_writes_nothing(athletes, body):
    before = state()
    said = _put_session(session_item()["session_yaml"] + body)
    assert "anchors, aliases and merge keys" in said
    assert state() == before


def test_nested_aliases_are_refused_before_anything_is_built():
    lines = ["l0: &l0 [x, x, x, x, x, x, x, x, x, x]"]
    for level in range(1, 4):
        lines.append(f"l{level}: &l{level} [{', '.join([f'*l{level - 1}'] * 10)}]")
    text = "\n".join(lines) + "\n"
    with pytest.raises(yaml.YAMLError, match="anchors, aliases and merge keys"):
        pi.load_item_yaml(text)
    with pytest.raises(PlanLoadError, match="anchors, aliases and merge keys"):
        yaml_load_text(text, source="a draft")


def test_a_draft_is_held_to_the_same_rule(athletes):
    text = session_item()["session_yaml"] + "more: &m [a]\n"
    said = refused("plan_audit", {"draft": {"items": [text]}})
    assert "anchors, aliases and merge keys" in said


def test_quoted_ampersands_stars_and_merge_keys_are_plain_text():
    text = HEAD + 'text: "&words, *words and <<"\n'
    assert pi.load_item_yaml(text)["text"] == "&words, *words and <<"


@pytest.mark.parametrize("value", [["a"] * 10_000, {"key": "a" * 10_000}, 10 ** 5_000],
                         ids=["list", "mapping", "long-number"])
def test_a_refusal_never_spells_out_what_is_no_scalar(value):
    shown = pi.clip(value)
    assert len(shown) <= pi.ECHO_MAX_CHARS and "aaaa" not in shown and "0000" not in shown and "'a'" not in shown


# ── what the store cannot hold ───────────────────────────────────────────────


@pytest.fixture
def statements():
    """Every statement this process sends with the marker in a parameter."""
    engine, seen = get_engine(), []

    def saw(_conn, _cursor, statement, parameters, _context, _many):
        if MARKER in repr(parameters):
            seen.append(statement.split("(")[0])

    event.listen(engine, "before_cursor_execute", saw)
    yield seen
    event.remove(engine, "before_cursor_execute", saw)


@pytest.mark.parametrize("bad", [NUL, SURROGATE], ids=["nul", "surrogate"])
@pytest.mark.parametrize("body", [
    'text: "{marker}{bad}"\n',
    'text: made up\n"{marker}{bad}": made up\n',
], ids=["value", "key"])
def test_an_unstorable_item_string_is_format_before_any_sql(athletes, statements, bad, body):
    said = _put_item(HEAD + body.format(marker=MARKER, bad=bad))
    assert said.startswith("ERROR: FORMAT: ") and "cannot be stored" in said and MARKER not in said
    assert statements == []


@pytest.mark.parametrize("bad", [NUL, SURROGATE], ids=["nul", "surrogate"])
def test_an_unstorable_session_string_is_refused_before_any_sql(athletes, statements, bad):
    said = _put_session(session_item()["session_yaml"].replace("title: Easy run", f'title: "{MARKER}{bad}"', 1))
    assert "cannot be stored" in said and MARKER not in said
    assert statements == []


def test_an_unstorable_item_reason_or_id_is_refused_before_any_sql(athletes, statements):
    said = refused("put_plan_items", {"items": [item(NOTE)], "brief": brief(), "reason": f"{MARKER}\x00"})
    assert said.startswith("ERROR: FORMAT: ") and "cannot be stored" in said
    said = refused("put_plan_items", {"items": [], "brief": brief(), "reason": "made up", "confirm": ["i_a\x00b"]})
    assert "database error" not in said
    assert statements == []


@pytest.mark.parametrize("tool, args", [
    ("put_sessions", {"items": []}),
    ("put_sessions", {"remove": [{"session_id": "s_aaaaaaaaaa", "base_revision": "new"}]}),
    ("plan_revert", {"session_id": "s_aaaaaaaaaa", "to_revision": 1}),
    ("plan_revert", {"write_id": "w_aaaaaaaaaaaaaaaa"}),
    ("plan_revert", {"item_id": "i_aaaaaaaaaaaa", "to_revision": 1}),
], ids=["put", "remove", "revert", "undo", "revert-item"])
def test_an_unstorable_reason_is_refused_on_every_plan_write(athletes, statements, tool, args):
    if tool == "put_sessions":
        args = {**args, "brief": brief()}
        if args.get("items") == []:
            args["items"] = [session_item()]
    said = refused(tool, {**args, "reason": f"{MARKER}\x00"})
    assert "cannot be stored" in said
    assert statements == []


@pytest.mark.parametrize("value", [
    "!!int abc", "0x_", "!!bool maybe", "!!float abc", "!!timestamp soon", "!!int ''", "!!binary aGk=",
    "9" * 5_000, "0x" + "F" * 5_000,
], ids=["int", "hex", "bool", "float", "timestamp", "empty-int", "binary", "long-number", "long-hex"])
def test_a_value_that_does_not_read_as_its_tag_is_format(athletes, value):
    said = _put_item(f"{HEAD}text: made up\nabout: {value}\n")
    assert said.startswith("ERROR: FORMAT: ") and said.endswith("Nothing was written.")


@pytest.mark.parametrize("value", ["!!int abc", "!!bool maybe", "!!timestamp soon", "2026-02-30", ".nan", "-.inf"])
def test_a_session_value_that_does_not_read_as_its_tag_is_a_named_refusal(value):
    with pytest.raises(PlanWriteError):
        dated_session(session_item()["session_yaml"] + f"purpose_note: {value}\n", where="a test")
    with pytest.raises(PlanLoadError):
        yaml_load_text(f"a: {value}\n", source="a test")


def test_yaml_nested_too_deeply_is_a_named_refusal_for_a_session():
    with pytest.raises(PlanLoadError, match="nested too deeply"):
        yaml_load_text("a: " + "[" * 5_000 + "]" * 5_000, source="a test")


def test_the_core_item_write_refuses_it_too():
    with pytest.raises(PlanItemsRefused) as caught:
        put_items(get_engine(), [pi.ItemPut(item_yaml=f'{HEAD}text: "a{NUL}b"\n', base_revision="new")],
                  reason="made up", author="mcp", stamp_measures=None, print_measure=None)
    assert caught.value.code == "FORMAT"


# ── what a tool hands out ────────────────────────────────────────────────────


def test_what_a_tool_hands_out_carries_no_alias():
    shared, day = ["run", "bike"], dt.date(2026, 12, 1)
    text = plan_store._item_yaml("i_aaaaaaaaaaaa", "note", "open", {"a": shared, "b": shared, "c": day, "d": day})
    assert "&id" not in text and "*id" not in text
    assert pi.load_item_yaml(text)["b"] == shared
    text = session_read._dump_yaml({"a": shared, "b": shared})
    assert "&id" not in text and "*id" not in text
    assert yaml_load_text(text, source="a read")["b"] == shared


BREAKS = {"nel": "\x85", "ls": "\u2028", "ps": "\u2029", "bom": "\ufeff", "cr": "\r", "lf": "\n", "tab": "\t"}


@pytest.mark.parametrize("char", BREAKS.values(), ids=BREAKS.keys())
@pytest.mark.parametrize("where", ["{0}words", "made{0}up", "made {0} up", "words{0}"])
def test_every_stored_text_reads_back_as_it_was(char, where):
    text = where.format(char)
    out = plan_store._item_yaml("i_aaaaaaaaaaaa", "note", "open", {"text": text})
    assert pi.load_item_yaml(out)["text"] == text
    assert yaml_load_text(session_read._dump_yaml({"text": text}), source="a read")["text"] == text


def test_a_fact_read_and_written_back_keeps_its_quote(athletes):
    quote = "made\x85up\u2028words"
    put = ok("put_plan_items", {"items": [{"item_yaml": yaml.safe_dump({**MINIMAL["fact"], "quote": quote}),
                                           "base_revision": "new"}], "brief": brief(), "reason": "made up"})
    (read,) = ok("plan_items", {"ids": [put["items"][0]["id"]]}, subject=SUBJECT)["items"]
    again = ok("put_plan_items", {"items": [{"item_yaml": read["item_yaml"], "base_revision": read["base_revision"]}],
                                  "brief": brief(), "reason": "made up"})
    assert again["items"][0]["status"] == "unchanged"
