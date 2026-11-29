"""The change log's schema at the head (migration ``8f75de16fc5b``), on the session's migrated database.

``answer_history`` and ``tool_calls`` are athlete-scoped under forced row-level security with the tenant
policy and no data-version trigger; ``plan_revisions`` checks the shape of a write id, and ``tool_calls`` that
a refusal code is a code, on a refusal alone (migration ``a7d3f9c2e614``). What the database
itself refuses is tested here with raw SQL, as any writer, past or future, would meet it. The rules every
table keeps (forced row-level security, the tenant policy) are ``test_head_schema.py``'s too.
"""

from __future__ import annotations

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from traen.db.context import use_athlete
from traen.db.session import open_session
from traen.db.tenancy import provision_user
from traen.db.tool_call_models import REFUSAL_CODE_PATTERN

TABLES = ("answer_history", "tool_calls")
WRITE = "w_0123456789abcdef"


def _question(s) -> None:
    s.execute(text(
        "INSERT INTO questions (id, prompt, kind, active_from, active_to, cadence, created_at) "
        "VALUES ('q_changelog01', 'Made-up prompt', 'scale_0_10', '2026-10-01', '2026-10-31', 'daily', "
        "'2026-10-01T08:00:00+00:00')"
    ))


def _history(s) -> None:
    s.execute(text(
        "INSERT INTO answer_history (id, question_id, answer_date, value, source, answered_at) "
        "VALUES (gen_random_uuid(), 'q_changelog01', '2026-10-02', '3', 'athlete', '2026-10-02T07:00:00+00:00')"
    ))


def _call(s, **row) -> None:
    values = {"tool": "plan_week", "duration_ms": 12, "outcome": "ok", "caller": "mcp",
              "client_ref": "0123456789abcdef0123456789abcdef", "client_family": "claude-ai", "refusal_code": None,
              **row}
    s.execute(text(
        "INSERT INTO tool_calls (id, tool, duration_ms, outcome, caller, client_ref, client_family, refusal_code) "
        "VALUES (gen_random_uuid(), :tool, :duration_ms, :outcome, :caller, :client_ref, :client_family, "
        ":refusal_code)"
    ), values)


def _revision(s, *, write_id: str | None, reverts: str | None = None) -> None:
    s.execute(text(
        "INSERT INTO plan_revisions (entity_kind, entity_id, revision, author, reason, ts, write_id, "
        "reverts_write_id) VALUES ('session', 's_changelog1', 1, 'test', 'made up', '2026-10-01T08:00:00+00:00', "
        ":write_id, :reverts)"
    ), {"write_id": write_id, "reverts": reverts})


def test_both_tables_are_under_forced_row_level_security_with_the_tenant_policy_and_no_trigger():
    with open_session() as s:
        for table in TABLES:
            enabled, forced = s.execute(text(
                "SELECT relrowsecurity, relforcerowsecurity FROM pg_class WHERE relname = :t"
            ), {"t": table}).one()
            assert (enabled, forced) == (True, True), table
            (policy,) = s.execute(text("SELECT qual FROM pg_policies WHERE tablename = :t"), {"t": table}).scalars()
            assert policy == "(athlete_id = (current_setting('app.athlete_id'::text))::uuid)"
            assert not s.execute(text(
                "SELECT 1 FROM pg_trigger t JOIN pg_class c ON c.oid = t.tgrelid "
                "WHERE c.relname = :t AND NOT t.tgisinternal"
            ), {"t": table}).first(), f"{table} carries a trigger; no page reads it"


def test_another_athlete_reads_no_row_of_either_table():
    alice, bob = provision_user("changelog-a@example.com"), provision_user("changelog-b@example.com")
    with use_athlete(alice), open_session() as s:
        _question(s)
        _history(s)
        _call(s)
    with use_athlete(alice), open_session() as s:
        assert [s.execute(text(f"SELECT count(*) FROM {t}")).scalar_one() for t in TABLES] == [1, 1]
    with use_athlete(bob), open_session() as s:
        assert [s.execute(text(f"SELECT count(*) FROM {t}")).scalar_one() for t in TABLES] == [0, 0]


def test_a_history_row_naming_another_athletes_question_is_refused():
    """A foreign-key check bypasses row-level security: the key carries the athlete, so a row naming
    a question id that exists only for another athlete finds no question of its own athlete."""
    alice, bob = provision_user("changelog-qa@example.com"), provision_user("changelog-qb@example.com")
    with use_athlete(alice), open_session() as s:
        _question(s)
    with pytest.raises(IntegrityError, match="fk_answer_history_question"):
        with use_athlete(bob), open_session() as s:
            _history(s)
    with use_athlete(alice), open_session() as s:
        _history(s)  # its own athlete's question: accepted
        assert s.execute(text("SELECT count(*) FROM answer_history")).scalar_one() == 1


def test_every_registered_tool_name_is_a_valid_call_and_free_text_is_refused():
    from traen.app.tools import iter_optional_tools, iter_tools

    names = [name for name, _fn in (*iter_tools(), *iter_optional_tools())]
    assert len(names) > 29
    with use_athlete(provision_user("changelog-tools@example.com")), open_session() as s:
        for name in names:
            _call(s, tool=name)
        assert s.execute(text("SELECT count(*) FROM tool_calls")).scalar_one() == len(names)
    with pytest.raises(IntegrityError, match="ck_tool_call_tool"):
        with use_athlete(provision_user("changelog-tools@example.com")), open_session() as s:
            _call(s, tool="plan week")


@pytest.mark.parametrize(("write_id", "reverts", "constraint"), [
    ("w_0123456789ABCDEF", None, "ck_plan_rev_write_id"),  # uppercase
    ("w_0123456789abcde", None, "ck_plan_rev_write_id"),  # 15 characters
    ("x_0123456789abcdef", None, "ck_plan_rev_write_id"),  # another prefix
    (None, WRITE, "ck_plan_rev_reverts_write_id"),  # an undo row with no write id of its own
    (WRITE, "w_nope", "ck_plan_rev_reverts_write_id"),
])
def test_a_malformed_write_id_is_refused(write_id, reverts, constraint):
    with pytest.raises(IntegrityError, match=constraint):
        with use_athlete(provision_user("changelog-ids@example.com")), open_session() as s:
            _revision(s, write_id=write_id, reverts=reverts)


def test_a_well_formed_write_id_and_its_undo_are_stored():
    with use_athlete(provision_user("changelog-ok@example.com")), open_session() as s:
        _revision(s, write_id=WRITE, reverts="w_fedcba9876543210")
        assert s.execute(text("SELECT write_id, reverts_write_id FROM plan_revisions")).one() == (
            WRITE, "w_fedcba9876543210")


@pytest.mark.parametrize(("row", "constraint"), [
    ({"outcome": "maybe"}, "ck_tool_call_outcome"),
    ({"caller": "web"}, "ck_tool_call_caller"),
    ({"duration_ms": -1}, "ck_tool_call_duration"),
    ({"client_ref": "0123456789ABCDEF0123456789ABCDEF"}, "ck_tool_call_client_ref"),
    ({"client_ref": "client-id-in-the-clear"}, "ck_tool_call_client_ref"),
    ({"client_family": "Mozilla/5.0"}, "ck_tool_call_client_family"),
    # A refusal code is a code: an upper-case word of at most 40 characters, never text ...
    ({"outcome": "refused", "refusal_code": "the week moved under the athlete"}, "ck_tool_call_refusal_code"),
    ({"outcome": "refused", "refusal_code": "ERROR: STALE_BRIEF: Call plan_brief()"}, "ck_tool_call_refusal_code"),
    ({"outcome": "refused", "refusal_code": "busy"}, "ck_tool_call_refusal_code"),
    ({"outcome": "refused", "refusal_code": "BUSY\n"}, "ck_tool_call_refusal_code"),
    ({"outcome": "refused", "refusal_code": "9BUSY"}, "ck_tool_call_refusal_code"),
    ({"outcome": "refused", "refusal_code": "_BUSY"}, "ck_tool_call_refusal_code"),
    ({"outcome": "refused", "refusal_code": ""}, "ck_tool_call_refusal_code"),
    # ... and only on a refusal.
    ({"outcome": "ok", "refusal_code": "BUSY"}, "ck_tool_call_refusal_code"),
    ({"outcome": "error", "refusal_code": "VALUE_ERROR"}, "ck_tool_call_refusal_code"),
])
def test_a_call_outside_its_lists_is_refused(row, constraint):
    with pytest.raises(IntegrityError, match=constraint):
        with use_athlete(provision_user("changelog-calls@example.com")), open_session() as s:
            _call(s, **row)


def test_a_call_from_the_command_line_needs_no_client_and_every_outcome_is_accepted():
    with use_athlete(provision_user("changelog-cli@example.com")), open_session() as s:
        for outcome in ("ok", "refused", "refused_no_brief", "refused_stale_brief", "error"):
            _call(s, outcome=outcome, caller="cli", client_ref=None, client_family=None)
        assert s.execute(text("SELECT count(*) FROM tool_calls")).scalar_one() == 5


def test_the_live_refusal_code_check_holds_the_models_pattern():
    """The pattern is stated once in Python (``REFUSAL_CODE_PATTERN``), which the recorder matches before
    insert, and frozen in a migration: a change to the constant fails here until a new migration lands."""
    with open_session() as s:
        definition = s.execute(text(
            "SELECT pg_get_constraintdef(oid) FROM pg_constraint "
            "WHERE conname = 'ck_tool_call_refusal_code' AND conrelid = CAST('public.tool_calls' AS regclass)"
        )).scalar_one()
    assert f"'{REFUSAL_CODE_PATTERN}'" in definition and "'refused%'" in definition, definition


def test_every_refusal_may_carry_a_code_and_needs_none():
    with use_athlete(provision_user("changelog-codes@example.com")), open_session() as s:
        for outcome, code in (("refused", "STALE_BASE_REVISION"), ("refused", "PAST_OR_DONE_REFUSED"),
                              ("refused_no_brief", "NO_BRIEF"), ("refused_stale_brief", "STALE_BRIEF"),
                              ("refused", "A" + "9_" * 19 + "Z"), ("refused", "B"), ("refused", None)):
            _call(s, outcome=outcome, refusal_code=code)
        assert s.execute(text("SELECT count(refusal_code), count(*) FROM tool_calls")).one() == (6, 7)
