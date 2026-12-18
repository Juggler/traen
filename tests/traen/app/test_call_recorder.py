"""The call recorder (package 1, PR E): one ``tool_calls`` row per call of a known tool.

Every call through the handler ``/mcp`` and ``traen tool`` run leaves one row: the tool's
registry name, its outcome (``ok``, ``refused``, ``error``) and a refusal's code, the calling
surface, a duration, and on ``/mcp`` the token's client reference and the client's family. Never
an argument, a result, a text or the raw User-Agent. The record fails open in a session of its own: neither
it nor the tool can undo the other's work. Another athlete sees none of the rows.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import json
import time

import anyio
import psycopg
import pytest
import time_machine
from sqlalchemy import func, select, text
from structlog.testing import capture_logs
from typer.testing import CliRunner

from tests.traen.app.oauth_sign_in import ACCEPT, signed_in_app, signed_in_tokens
from tests.traen.app.oauth_sign_in import SUBJECT as SIGNED_IN
from tests.traen.app.plan_tool_calls import run_yaml
from tests.traen.audit_yaml import endurance_session, week_yaml
from tests.traen.mcp_calls import mcp_result
from tests.traen.plan_seed import seed_week
from traen.app.mcp import calls, oauth
from traen.app.mcp.calls import CallClient, client_family, mcp_client, outcome_of, record_call, refusal_code_of
from traen.app.mcp.toolspec import spec_for
from traen.app.tools.plan_gate import refused_when_busy
from traen.app.tools.sync import SyncRefused
from traen.cli import app
from traen.coach.write import PastOrDoneRefused, PlanWriteConflict, PlanWriteError
from traen.coach.write.txn import raise_if_stale
from traen.coach.write.validate import refuse_structure_in_prose
from traen.db.coach_models import PlanRevision
from traen.db.context import use_athlete
from traen.db.models import RawActivity
from traen.db.session import open_session
from traen.db.tenancy import NoSubjectError, UnknownSubjectError, provision_user, use_subject
from traen.db.tool_call_models import ToolCall
from traen.interactions.session_report import SessionReportError
from traen.plan.session_read import CoachReadError
from traen.refusal import CodedRefused, Refused
from traen.sync.manual import ManualLogError

SUBJECT = "github|call-recorder"
OTHER = "github|call-recorder-other"
#: Monday 2026-10-12 (2026-W42), midday.
CLOCK = dt.datetime(2026, 10, 12, 12, 0, tzinfo=dt.timezone.utc)
RUN = "s_callrec001"
#: Made-up text no column of a row may ever hold.
MARKER = "Quokka-Zebra-7731-marker"


@pytest.fixture(autouse=True)
def _plan():
    provision_user(SUBJECT)
    with time_machine.travel(CLOCK, tick=False), use_subject(SUBJECT):
        seed_week(week_yaml("2026-W42", [
            endurance_session(sport="run", day="tue", minutes=45, workout_type="easy", sid=RUN, title="Easy run"),
        ]))


def _call(name: str, args: dict, *, subject: str = SUBJECT, caller: str = "mcp"):
    return mcp_result(subject, name, args, clock=CLOCK, caller=caller)


def _rows(subject: str = SUBJECT) -> list[ToolCall]:
    with use_athlete(provision_user(subject)), open_session() as s:
        rows = s.execute(select(ToolCall).order_by(ToolCall.called_at, ToolCall.id)).scalars().all()
        for row in rows:
            s.expunge(row)
        return rows


def _only_row(subject: str = SUBJECT) -> ToolCall:
    (row,) = _rows(subject)
    return row


def _values(row: ToolCall) -> list[str]:
    return [str(getattr(row, column.key)) for column in ToolCall.__table__.columns]


def _revision_count() -> int:
    with use_athlete(provision_user(SUBJECT)), open_session() as s:
        return s.execute(select(func.count()).select_from(PlanRevision)).scalar_one()


# ── one row per call, with its outcome ─────────────────────────────────────────


def test_a_successful_call_leaves_one_ok_row_with_its_duration(monkeypatch):
    import traen.coach.write as write

    real = write.session_revisions

    def slow(*args, **kwargs):
        time.sleep(0.05)
        return real(*args, **kwargs)

    monkeypatch.setattr(write, "session_revisions", slow)
    result = _call("plan_history", {"session_id": RUN})
    assert result.is_error is False
    row = _only_row()
    assert (row.tool, row.outcome, row.caller) == ("plan_history", "ok", "mcp")
    assert 50 <= row.duration_ms < 30_000
    assert row.client_ref is None and row.client_family is None  # no client given
    assert row.refusal_code is None


def test_invalid_arguments_are_refused_before_the_tool_starts_and_recorded():
    result = _call("plan_history", {"session_id": RUN, "bogus": MARKER})
    assert result.is_error and "invalid arguments for plan_history" in result.output
    row = _only_row()
    assert (row.tool, row.outcome, row.caller) == ("plan_history", "refused", "mcp")
    assert row.refusal_code == "INVALID_ARGUMENTS"
    assert 0 <= row.duration_ms < 30_000


def test_a_gate_refusal_is_refused_and_the_refused_write_leaves_the_plan_alone():
    token = _call("plan_session", {"session_id": RUN})
    stale = json.loads(token.output)["base_revision"]
    item = {"session_yaml": run_yaml("2026-10-13", sid=RUN, minutes=40), "base_revision": stale}
    first = _call("put_sessions", {"items": [item], "reason": "shorter"})
    assert first.is_error is False, first.output
    before = _revision_count()
    second = _call("put_sessions", {"items": [item], "reason": "shorter again"})  # the token is stale now
    assert second.is_error, second.output
    assert _revision_count() == before  # the tool's own transaction wrote nothing ...
    rows = _rows()
    assert [(r.tool, r.outcome, r.refusal_code) for r in rows] == [
        ("plan_session", "ok", None), ("put_sessions", "ok", None), ("put_sessions", "refused", "STALE_BASE_REVISION"),
    ]  # ... and its failure did not stop the record


def test_the_tools_named_refusal_is_refused():
    result = _call("plan_history", {"session_id": "s_nosuchone1"})
    assert result.is_error and result.output == "ERROR: no revisions recorded for session 's_nosuchone1' — check the id"
    row = _only_row()
    assert (row.outcome, row.refusal_code) == ("refused", "REFUSED")


def test_a_bare_value_error_a_library_raises_deep_in_a_read_is_an_error(monkeypatch):
    """A ``ValueError`` from a library inside the read is a fault, not a refusal; the caller's
    text is as it always was."""
    import ipaddress

    import traen.coach.write as write

    monkeypatch.setattr(write, "session_revisions", lambda *a, **k: ipaddress.ip_address("not-an-address"))
    result = _call("plan_history", {"session_id": RUN})
    assert result.is_error and result.output == "ERROR: 'not-an-address' does not appear to be an IPv4 or IPv6 address"
    assert _only_row().outcome == "error"


def test_the_class_alone_says_refusal_wherever_it_was_raised():
    """The core's own refusal (here the check-in's answer gate) is ``refused``; a bare ``ValueError``
    is an error even when traen's own code raised it."""
    from traen.interactions import store
    from traen.zone_defaults import get_defaults

    with pytest.raises(Refused) as caught:
        store.answer_value("scale_0_10", "eleven")
    assert outcome_of(caught.value) == "refused"
    with pytest.raises(ValueError) as caught:
        get_defaults("rowing", "power")  # traen's own raise, marking a call no caller can make
    assert type(caught.value) is ValueError and outcome_of(caught.value) == "error"


def test_the_logs_own_check_on_what_the_caller_sent_is_a_refusal():
    """``log_activity`` builds its log from the call; a duplicate set is refused there, by the
    log's model, and is the tool's refusal, not a failure."""
    one = {"block_index": 0, "item_index": 0, "set_index": 1, "title": "Back squat", "status": "done",
           "mode": "reps", "load_unit": "kg", "load_semantics": "external", "side": "bilateral",
           "actual_reps": 8, "actual_load": 60.0}
    result = _call("log_activity", {"sport": "strength", "title": "Gym", "date": "2026-10-12",
                                    "duration_minutes": 45, "strength_sets": [one, one]})
    assert result.is_error and "coordinates must be unique" in result.output
    assert [(r.tool, r.outcome) for r in _rows()] == [("log_activity", "refused")]


@pytest.mark.parametrize("exc", [KeyError("boom"), TypeError("boom"), psycopg.errors.UniqueViolation("boom")])
def test_an_unexpected_exception_or_a_database_error_is_an_error(monkeypatch, exc):
    import traen.coach.write as write

    def broken(*args, **kwargs):
        raise exc

    monkeypatch.setattr(write, "session_revisions", broken)
    result = _call("plan_history", {"session_id": RUN})
    assert result.is_error
    row = _only_row()
    assert (row.tool, row.outcome, row.refusal_code) == ("plan_history", "error", None)


@pytest.mark.parametrize("exc, outcome", [
    (Refused("unknown sport"), "refused"),
    (ValueError("a bare one"), "error"),
    (PlanWriteConflict("moved"), "refused"),
    (PastOrDoneRefused("past"), "refused"),
    (CoachReadError("no session"), "refused"),
    (SyncRefused("not connected"), "refused"),
    (NoSubjectError("none"), "refused"),
    (UnknownSubjectError("unknown"), "refused"),
    (SessionReportError("bad report"), "refused"),
    (ManualLogError("bad log"), "refused"),
    (KeyError("k"), "error"),
    (AttributeError("a"), "error"),
    (RuntimeError("r"), "error"),
    (json.JSONDecodeError("bad", "x", 0), "error"),  # a library's ValueError subclass
    (psycopg.OperationalError("db"), "error"),
])
def test_the_refusal_rule_on_each_side(exc, outcome):
    assert outcome_of(exc) == outcome


def test_a_pydantic_error_inside_a_tool_body_is_an_error():
    from pydantic import BaseModel, ValidationError

    class M(BaseModel):
        n: int

    with pytest.raises(ValidationError) as caught:
        M.model_validate({"n": "x"})
    assert outcome_of(caught.value) == "error"


def test_a_conflict_raised_from_a_database_error_is_still_the_refusal_it_was_written_as():
    def lose_the_race():
        try:
            raise psycopg.errors.UniqueViolation("lost the race")
        except psycopg.Error as db:
            raise PlanWriteConflict("CONFLICT: created by another writer") from db

    with pytest.raises(PlanWriteConflict) as caught:
        lose_the_race()
    assert isinstance(caught.value.__cause__, psycopg.errors.UniqueViolation)
    assert outcome_of(caught.value) == "refused"


def test_a_classification_that_raises_is_an_error_and_never_replaces_the_answer(monkeypatch):
    """The caller's answer is made before the outcome is classified, and a classification
    that fails reads ``error``: the tool's own text still reaches the caller."""

    class Odd(Exception):
        def __str__(self) -> str:
            return "odd failure"

    class Trap(type):
        def __instancecheck__(cls, instance):
            raise RuntimeError("classification broke")

    monkeypatch.setattr(calls, "Refused", Trap("Trap", (Exception,), {}))
    assert outcome_of(Odd()) == "error"

    import traen.coach.write as write

    def broken(*args, **kwargs):
        raise Odd()

    monkeypatch.setattr(write, "session_revisions", broken)
    result = _call("plan_history", {"session_id": RUN})
    assert result.is_error and result.output == "ERROR: odd failure"
    assert [(r.tool, r.outcome) for r in _rows()] == [("plan_history", "error")]


def test_a_broken_yaml_item_is_refused_with_the_loaders_own_words():
    """A put_sessions item whose YAML does not parse is the caller's to fix: ``refused``, and
    the text it reads is the loader's, word for word."""
    from traen.plan.file_io import PlanLoadError, yaml_load_text

    broken = "id: s_callrec001\nday: 2026-10-13\nsport: [run\n"
    with pytest.raises(PlanLoadError) as loader:
        yaml_load_text(broken, source="put_sessions items[0]")
    result = _call("put_sessions", {"items": [{"session_yaml": broken, "base_revision": "new"}],
                                    "reason": "broken yaml"})
    assert result.is_error
    assert result.output == f"ERROR: {loader.value}"
    assert [(r.tool, r.outcome, r.refusal_code) for r in _rows()] == [("put_sessions", "refused", "PLAN_WRITE_ERROR")]


# ── which refusal: the code ───────────────────────────────────────────────────

#: A run whose work step holds its set in prose: ``STRUCTURE_IN_PROSE``.
PROSE = run_yaml("2026-10-13", sid=RUN).replace(
    "      name: main\n", "      name: main\n      description: 6x800m @ 3:20/km, 90s jog\n"
)


def _busy() -> CodedRefused:
    """What a plan write whose lock wait ran out raises: Postgres' own 55P03, through the gate."""
    with pytest.raises(CodedRefused) as caught:
        with refused_when_busy("put_sessions"), use_athlete(provision_user(SUBJECT)), open_session() as s:
            s.execute(text("DO $$ BEGIN RAISE EXCEPTION USING ERRCODE = '55P03'; END $$"))
    return caught.value


def _stale() -> PlanWriteConflict:
    with pytest.raises(PlanWriteConflict) as caught:
        raise_if_stale("r_stale", "r_current", what=f"session {RUN}", reread=f"plan_session('{RUN}')")
    return caught.value


def _prose() -> PlanWriteError:
    from traen.coach.write import dated_session

    with pytest.raises(PlanWriteError) as caught:
        refuse_structure_in_prose({"2026-W42": [dated_session(PROSE, where="test").model]})
    return caught.value


class AClassCodeFarLongerThanTheColumnTakes(Refused):
    code = "A_CLASS_CODE_FAR_LONGER_THAN_THE_COLUMN_TAKES"


class CodeThatBreaksError(CodedRefused):
    @property
    def code(self):
        raise RuntimeError("no code")

    @code.setter
    def code(self, value):
        pass


@pytest.mark.parametrize("make, code", [
    (lambda: CodedRefused("NO_BRIEF", "no token"), "NO_BRIEF"),
    (lambda: CodedRefused("STALE_BRIEF", "old token"), "STALE_BRIEF"),
    (lambda: CodedRefused("FORMAT", "a NUL"), "FORMAT"),
    (_busy, "BUSY"),
    (_stale, "STALE_BASE_REVISION"),
    (_prose, "STRUCTURE_IN_PROSE"),
    (lambda: PlanWriteConflict("CONFLICT: created by another writer"), "PLAN_WRITE_CONFLICT"),
    (lambda: PastOrDoneRefused("past"), "PAST_OR_DONE_REFUSED"),
    (lambda: PlanWriteError("nothing to write"), "PLAN_WRITE_ERROR"),
    (lambda: SyncRefused("not connected"), "SYNC_REFUSED"),
    (lambda: CoachReadError("no session"), "COACH_READ_ERROR"),
    (lambda: NoSubjectError("none"), "NO_SUBJECT_ERROR"),
    (lambda: SessionReportError("bad report"), "SESSION_REPORT_ERROR"),
    (lambda: ManualLogError("bad log"), "MANUAL_LOG_ERROR"),
    (lambda: Refused("unknown sport"), "REFUSED"),
    (lambda: Refused("unknown sport", code="UNKNOWN_SPORT"), "UNKNOWN_SPORT"),
    # A code that is not one falls back to the class's own, never to the text.
    (lambda: CodedRefused("stale brief", "lower case"), "REFUSED"),
    (lambda: CodedRefused(MARKER, "free text"), "REFUSED"),
    (lambda: PlanWriteError("x", code="BUSY\n"), "PLAN_WRITE_ERROR"),
    (lambda: PlanWriteError("x", code="A" * 41), "PLAN_WRITE_ERROR"),
    (lambda: AClassCodeFarLongerThanTheColumnTakes("x"), None),
    (lambda: ValueError("not a refusal"), None),
    (lambda: CodeThatBreaksError("NO_BRIEF", "x"), None),  # never raises
])
def test_each_refusal_has_its_code(make, code):
    assert refusal_code_of(make()) == code


def test_a_coded_write_refusal_reads_as_it_did_before():
    """The code rides beside the message, never in it: what the caller reads is unchanged."""
    stale, prose = _stale(), _prose()
    assert str(stale).startswith("CONFLICT: ") and "STALE_BASE_REVISION" not in str(stale)
    assert str(prose).startswith("validation blocked the write (fail-closed):\n  [STRUCTURE_IN_PROSE] ")
    assert stale.args == (str(stale),) and prose.args == (str(prose),)
    assert PlanWriteError("plain").code == "PLAN_WRITE_ERROR"


def test_through_the_handler_each_refusal_is_recorded_with_its_code():
    token = json.loads(_call("plan_session", {"session_id": RUN}).output)["base_revision"]
    written = _call("put_sessions", {"items": [{"session_yaml": PROSE, "base_revision": token}], "reason": "x"})
    assert written.is_error and "[STRUCTURE_IN_PROSE]" in written.output
    no_brief = mcp_result(SUBJECT, "put_sessions", {"items": [], "reason": "x"}, clock=CLOCK, fill_brief=False)
    assert no_brief.output.startswith("ERROR: NO_BRIEF: ")
    unstorable = _call("plan_history", {"session_id": "s_nul\x00here"})
    assert unstorable.output.startswith("ERROR: FORMAT: ")
    assert [(r.tool, r.outcome, r.refusal_code) for r in _rows()] == [
        ("plan_session", "ok", None),
        ("put_sessions", "refused", "STRUCTURE_IN_PROSE"),
        ("put_sessions", "refused_no_brief", "NO_BRIEF"),
        ("plan_history", "refused", "FORMAT"),
    ]


@pytest.mark.parametrize("outcome, code, stored", [
    ("refused", "BUSY", "BUSY"),
    ("refused_stale_brief", "STALE_BRIEF", "STALE_BRIEF"),
    ("refused", None, None),
    ("ok", "BUSY", None),  # a code only on a refusal ...
    ("error", "VALUE_ERROR", None),
    ("refused", "busy", None),  # ... and only one that fits, so the CHECK never drops the row
    ("refused", "BUSY\n", None),
    ("refused", "A" * 41, None),
    ("refused", f"ERROR: {MARKER}", None),
    ("refused", 42, None),
])
def test_the_record_keeps_a_code_on_a_refusal_alone_and_only_one_that_fits(outcome, code, stored):
    with capture_logs() as logs:
        record_call(SUBJECT, tool="plan_week", caller="mcp", outcome=outcome, duration_ms=3, client=CallClient(),
                    refusal_code=code)
    assert not [e for e in logs if e["event"] == "tool call record failed"]
    row = _only_row()
    assert (row.outcome, row.refusal_code) == (outcome, stored)


# ── the calling surface and the client ────────────────────────────────────────


@pytest.fixture
def client(monkeypatch):
    with signed_in_app(monkeypatch) as c:
        yield c


def _rpc(client, token: str, params: dict, user_agent: str | None):
    headers = {**ACCEPT, "Authorization": f"Bearer {token}", "MCP-Protocol-Version": "2025-11-25"}
    if user_agent is not None:
        headers["User-Agent"] = user_agent
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": params}
    return client.post("/mcp", json=body, headers=headers).json()["result"]


@pytest.mark.parametrize("user_agent, family", [
    ("Claude-User", "claude-ai"),
    ("claude-code/2.0.31 (cli)", "claude-code"),
    ("openai-mcp/1.0.0", "chatgpt"),
    ("Mozilla/5.0 (compatible; ChatGPT-User/1.0)", "chatgpt"),
    (f"curl/8.4.0 {MARKER}", "other"),
    (None, "other"),  # the test client's own agent, which names no client
])
def test_through_mcp_the_row_holds_the_tokens_reference_and_the_mapped_family(client, user_agent, family):
    registered, token = signed_in_tokens(client)
    before = len(_rows(SIGNED_IN))
    result = _rpc(client, token["access_token"], {"name": "read_authoring_contract", "arguments": {}}, user_agent)
    assert result["isError"] is False
    rows = _rows(SIGNED_IN)
    assert len(rows) == before + 1
    row = rows[-1]
    assert (row.tool, row.outcome, row.caller) == ("read_authoring_contract", "ok", "mcp")
    assert row.client_ref == oauth.client_ref(registered["client_id"])
    assert row.client_ref != registered["client_id"]  # the reference, never the raw client id
    assert row.client_family == family
    if user_agent is not None:
        assert not any(user_agent in value or MARKER in value for value in _values(row))


def test_through_mcp_an_unknown_tool_records_nothing(client):
    _, token = signed_in_tokens(client)
    result = _rpc(client, token["access_token"], {"name": f"drop_tables_{MARKER}", "arguments": {}}, "Claude-User")
    assert result["isError"] is True and "no tool named" in result["content"][0]["text"]
    assert _rows(SIGNED_IN) == []


@pytest.mark.parametrize("agent, family", [
    ("Claude-User", "claude-ai"), ("claude-ai/0.1.0", "claude-ai"), ("CLAUDE-CODE/1.0", "claude-code"),
    ("openai-mcp/1.0.0", "chatgpt"), ("", "other"), (None, "other"), ("python-httpx/0.28", "other"),
])
def test_the_family_mapping_is_closed(agent, family):
    assert client_family(agent) == family


def test_a_client_ref_of_the_wrong_shape_is_kept_as_null():
    assert mcp_client("not-a-ref", "Claude-User") == CallClient(client_ref=None, client_family="claude-ai")
    assert mcp_client("a" * 32, None).client_ref == "a" * 32


def test_from_the_command_line_the_caller_is_cli_and_both_client_fields_are_null():
    with time_machine.travel(CLOCK, tick=False):
        result = CliRunner().invoke(app, ["tool", "plan_history", f"session_id={RUN}"],
                                    env={"TRAEN_SUBJECT": SUBJECT})
    assert result.exit_code == 0, result.stderr
    row = _only_row()
    assert (row.tool, row.outcome, row.caller) == ("plan_history", "ok", "cli")
    assert row.client_ref is None and row.client_family is None


def test_a_caller_the_table_does_not_know_records_nothing():
    with capture_logs() as logs:
        result = _call("plan_history", {"session_id": RUN}, caller="chat")
    assert result.is_error is False
    assert _rows() == []
    assert not [e for e in logs if e["event"] == "tool call record failed"]  # not even tried


# ── failing open, and the two transactions ────────────────────────────────────


@contextlib.contextmanager
def _read_only_session():
    """A session whose transaction is read-only, as the read-only role's inserts fail."""
    with open_session() as session:
        session.execute(text("SET TRANSACTION READ ONLY"))
        yield session


def test_a_failed_insert_changes_nothing_the_tool_returns_and_logs_type_and_sqlstate_only(monkeypatch):
    expected = _call("plan_history", {"session_id": RUN})
    assert len(_rows()) == 1
    monkeypatch.setattr(calls, "side_session", _read_only_session)
    with capture_logs() as logs:
        result = _call("plan_history", {"session_id": RUN})
    assert result == expected
    assert len(_rows()) == 1  # the second call's record was refused
    (warning,) = [e for e in logs if e["event"] == "tool call record failed"]
    assert warning == {"event": "tool call record failed", "log_level": "warning", "tool": "plan_history",
                       "error_type": "ReadOnlySqlTransaction", "sqlstate": "25006"}


def test_a_broken_session_never_fails_the_call(monkeypatch):
    def broken(subject):
        raise psycopg.OperationalError(f"connection to postgresql://u:{MARKER}@h failed")

    monkeypatch.setattr(calls, "scope_transaction_to_subject", lambda session, subject: broken(subject))
    with capture_logs() as logs:
        result = _call("plan_history", {"session_id": RUN})
    assert result.is_error is False
    (warning,) = [e for e in logs if e["event"] == "tool call record failed"]
    assert warning["error_type"] == "OperationalError" and MARKER not in repr(warning)
    assert _rows() == []


def test_an_unprovisioned_subject_records_nothing_anywhere_and_the_call_answers_as_before():
    """The tenancy helper refuses a subject no user has, so nothing is written under whatever
    athlete the connection began with (here the command line's default tenant)."""
    from traen.db.context import DEFAULT_ATHLETE_ID

    def default_tenant_rows() -> int:
        with use_athlete(DEFAULT_ATHLETE_ID), open_session() as s:
            return s.execute(select(func.count()).select_from(ToolCall)).scalar_one()

    before = default_tenant_rows()
    with capture_logs() as logs:
        result = _call("plan_history", {"session_id": RUN}, subject="github|nobody-provisioned")
    assert result.is_error and "no user provisioned" in result.output  # the tool's own refusal
    assert default_tenant_rows() == before
    assert _rows() == []
    (warning,) = [e for e in logs if e["event"] == "tool call record failed"]
    assert (warning["log_level"], warning["error_type"], warning["sqlstate"]) == (
        "warning", "UnknownSubjectError", None)


def test_the_scope_helper_refuses_an_unknown_subject():
    from traen.db.tenancy import scope_transaction_to_subject

    with pytest.raises(UnknownSubjectError), open_session() as s:
        scope_transaction_to_subject(s, "github|nobody-provisioned")


def test_from_the_command_line_a_read_only_failure_logs_at_debug_and_any_other_still_warns(monkeypatch):
    """``traen tool`` on the read-only role cannot write its record: expected, so debug only
    (stderr stays the tool's). The same failure from /mcp, and any other failure from the
    command line, still warn."""
    monkeypatch.setattr(calls, "side_session", _read_only_session)
    with capture_logs() as logs:
        _call("plan_history", {"session_id": RUN}, caller="cli")
        _call("plan_history", {"session_id": RUN}, caller="mcp")
    levels = [(e["log_level"], e["sqlstate"]) for e in logs if e["event"] == "tool call record failed"]
    assert levels == [("debug", "25006"), ("warning", "25006")]

    monkeypatch.undo()

    def locked_out(session, subject):
        raise psycopg.errors.LockNotAvailable("busy")

    monkeypatch.setattr(calls, "scope_transaction_to_subject", locked_out)
    with capture_logs() as logs:
        _call("plan_history", {"session_id": RUN}, caller="cli")
    assert [e["log_level"] for e in logs if e["event"] == "tool call record failed"] == ["warning"]


def test_a_tool_that_could_not_reach_the_database_is_answered_without_a_second_wait(monkeypatch):
    """A connection-level failure means the record would fail too: it is skipped, so the
    caller's answer does not wait for it."""
    import traen.coach.write as write

    def unreachable(*args, **kwargs):
        raise psycopg.OperationalError("connection failed")

    tried: list[str] = []
    monkeypatch.setattr(write, "session_revisions", unreachable)
    monkeypatch.setattr(calls, "scope_transaction_to_subject", lambda session, subject: tried.append(subject))
    result = _call("plan_history", {"session_id": RUN})
    assert result.is_error
    assert tried == []  # the recorder never opened its transaction


@pytest.mark.parametrize("exc, unreachable", [
    (psycopg.OperationalError("no sqlstate: the connection failed"), True),
    (psycopg.errors.AdminShutdown("57P01"), True),
    (psycopg.errors.QueryCanceled("57014: a statement timed out"), False),
    (psycopg.errors.UniqueViolation("23505"), False),
    (ValueError("not a database error"), False),
])
def test_which_failures_mean_the_database_is_unreachable(exc, unreachable):
    assert calls.database_unreachable(exc) is unreachable


def test_a_held_lock_delays_the_answer_by_the_records_bound_and_no_more(monkeypatch):
    """The record waits at most ``RECORD_TIMEOUT`` for a lock (here shortened): a row lock held
    on the athlete blocks the record's foreign-key check; the call still answers, the record
    gives up at its bound."""
    import threading

    from traen.db.identity import Athlete
    from traen.db.session import get_engine

    monkeypatch.setattr(calls, "RECORD_TIMEOUT", "300ms")
    athlete_id = provision_user(SUBJECT)
    holder = get_engine().connect()
    held = holder.begin()
    holder.execute(select(Athlete.id).where(Athlete.id == athlete_id).with_for_update())
    release = threading.Timer(6.0, held.rollback)  # a broken bound fails the timing, never hangs
    release.start()
    try:
        with capture_logs() as logs:
            started = time.perf_counter()
            result = _call("plan_history", {"session_id": RUN})
            elapsed = time.perf_counter() - started
    finally:
        release.cancel()
        if held.is_active:
            held.rollback()
        holder.close()
    assert result.is_error is False
    assert elapsed < 3.0, elapsed
    (warning,) = [e for e in logs if e["event"] == "tool call record failed"]
    # Whichever of the two equal bounds fires first: the lock wait (55P03) or the statement (57014).
    assert warning["sqlstate"] in {"55P03", "57014"}
    assert _rows() == []


def _hold(engine, n: int) -> list:
    """Check out ``n`` connections of ``engine``'s pool and keep them."""
    return [engine.connect() for _ in range(n)]


def test_a_full_shared_pool_never_queues_the_record():
    """Every connection of the shared pool is checked out: the record still lands at once, on
    its own pool."""
    from traen.db.session import get_engine

    engine = get_engine()
    held = _hold(engine, engine.pool.size() + engine.pool._max_overflow)
    try:
        started = time.perf_counter()
        calls.record_call(SUBJECT, tool="plan_history", caller="mcp", outcome="ok", duration_ms=1,
                          client=CallClient())
        elapsed = time.perf_counter() - started
    finally:
        for conn in held:
            conn.close()
    assert elapsed < 2.0, elapsed
    assert [(r.tool, r.outcome) for r in _rows()] == [("plan_history", "ok")]


def test_a_full_side_pool_gives_the_record_up_at_its_bound():
    """The recorder's own pool exhausted: the record waits ``SIDE_POOL_TIMEOUT`` for a
    connection, no longer, and fails open with the pool's timeout logged."""
    from traen.db.session import SIDE_POOL_TIMEOUT, get_side_engine

    engine = get_side_engine()
    held = _hold(engine, engine.pool.size() + engine.pool._max_overflow)
    try:
        with capture_logs() as logs:
            started = time.perf_counter()
            calls.record_call(SUBJECT, tool="plan_history", caller="mcp", outcome="ok", duration_ms=1,
                              client=CallClient())
            elapsed = time.perf_counter() - started
    finally:
        for conn in held:
            conn.close()
    assert SIDE_POOL_TIMEOUT - 0.5 < elapsed < SIDE_POOL_TIMEOUT + 2.0, elapsed
    (warning,) = [e for e in logs if e["event"] == "tool call record failed"]
    assert warning["error_type"] == "TimeoutError"
    assert _rows() == []


def test_a_failed_record_does_not_roll_back_the_tools_write(monkeypatch):
    monkeypatch.setattr(calls, "side_session", _read_only_session)
    result = _call("log_activity", {"sport": "run", "title": "Recorded or not", "date": "2026-10-12",
                                    "duration_minutes": 30})
    assert result.is_error is False, result.output
    with use_athlete(provision_user(SUBJECT)), open_session() as s:
        assert s.execute(select(func.count()).select_from(RawActivity)
                         .where(RawActivity.provider == "manual")).scalar_one() == 1
    assert _rows() == []


def test_the_record_is_its_own_transaction_after_the_tool_has_finished(monkeypatch):
    """The recorder opens its session only once the tool's own scope has closed."""
    import traen.app.mcp.toolspec as toolspec

    seen: list[object] = []
    real = calls.record_call

    def spy(subject, **kwargs):
        from traen.db.context import _current_athlete
        from traen.db.tenancy import _current_subject

        seen.append((_current_subject.get(), _current_athlete.get()))
        real(subject, **kwargs)

    monkeypatch.setattr(toolspec, "record_call", spy)
    _call("plan_history", {"session_id": RUN})
    assert seen == [(None, None)]  # no tool scope is open around the record
    assert len(_rows()) == 1


# ── what a row never holds, and who sees it ───────────────────────────────────


def test_a_row_holds_no_argument_and_no_result_text():
    reason = f"moved for {MARKER}"
    token = json.loads(_call("plan_session", {"session_id": RUN}).output)["base_revision"]
    item = {"session_yaml": run_yaml("2026-10-13", sid=RUN, minutes=40, title=MARKER), "base_revision": token}
    written = _call("put_sessions", {"items": [item], "reason": reason})
    assert written.is_error is False, written.output
    history = _call("plan_history", {"session_id": RUN})
    assert MARKER in history.output  # the result carries the marker ...
    refused = _call("plan_history", {"session_id": RUN, "note": MARKER})
    assert refused.is_error
    rows = _rows()
    assert [r.tool for r in rows] == ["plan_session", "put_sessions", "plan_history", "plan_history"]
    for row in rows:  # ... and no row does
        assert not any(MARKER in value for value in _values(row)), _values(row)
    assert [r.refusal_code for r in rows] == [None, None, None, "INVALID_ARGUMENTS"]  # a code, never the text
    # Exactly the columns the owner approved, and nothing else.
    assert {c.key for c in ToolCall.__table__.columns} == {
        "id", "athlete_id", "tool", "called_at", "duration_ms", "outcome", "caller", "client_ref", "client_family",
        "refusal_code",
    }


def test_another_athlete_sees_none_of_the_rows():
    provision_user(OTHER)
    _call("plan_history", {"session_id": RUN})
    _call("plan_history", {"session_id": RUN, "bogus": 1})
    assert len(_rows()) == 2
    assert _rows(OTHER) == []
    _call("read_authoring_contract", {}, subject=OTHER)
    assert [r.tool for r in _rows(OTHER)] == ["read_authoring_contract"]
    assert len(_rows()) == 2


def test_a_recorded_call_leaves_the_page_cache_alone():
    """A read's record is a write to ``tool_calls``, which no page reads: the athlete's data
    version, which empties the page cache when it moves, stays where it was."""

    def version() -> int:
        with use_athlete(provision_user(SUBJECT)), open_session() as s:
            return s.execute(text(
                "SELECT coalesce((SELECT version FROM athlete_data_versions"
                " WHERE athlete_id = current_setting('app.athlete_id')::uuid), 0)")).scalar_one()

    before = version()
    _call("plan_history", {"session_id": RUN})
    assert len(_rows()) == 1
    assert version() == before


def test_spec_for_records_the_cli_caller_without_a_client():
    from traen.app import tools

    spec = spec_for("plan_history", tools.plan_history, SUBJECT, caller="cli")
    with time_machine.travel(CLOCK, tick=False):
        anyio.run(spec.handler, {"session_id": RUN})
    row = _only_row()
    assert (row.caller, row.client_ref, row.client_family) == ("cli", None, None)


# The client fingerprint (WORKLOG D271): names only, logged once per process.


def test_a_fingerprint_keeps_names_and_drops_every_value():
    from traen.app.mcp.calls import client_fingerprint

    fingerprint = client_fingerprint(
        f"claude-code/2.0.31 (cli; {MARKER}) node/22.1",
        ["Authorization", "User-Agent", "X-Odd Header!", "mcp-protocol-version"],
        ["claudecode/toolUseId", "progressToken", f"{MARKER} value"],
    )
    assert fingerprint.family == "claude-code"
    assert fingerprint.ua_products == ("claude-code", "node")
    assert fingerprint.header_names == ("authorization", "mcp-protocol-version", "user-agent")
    assert fingerprint.meta_keys == ("claudecode/tooluseid", "progresstoken")
    assert MARKER.lower() not in repr(fingerprint).lower() and "2.0.31" not in repr(fingerprint)


def test_through_mcp_a_new_fingerprint_is_logged_once_with_names_only(client, monkeypatch):
    from traen.app.mcp import server

    monkeypatch.setattr(server, "_SEEN_FINGERPRINTS", set())
    _, token = signed_in_tokens(client)
    params = {"name": "read_authoring_contract", "arguments": {}, "_meta": {"claudecode/toolUseId": MARKER}}
    with capture_logs() as logs:
        for _ in range(2):
            assert _rpc(client, token["access_token"], params, f"claude-code/2.0.31 {MARKER}")["isError"] is False
    seen = [entry for entry in logs if entry["event"] == "mcp.client_seen"]
    assert len(seen) == 1
    assert seen[0]["family"] == "claude-code" and seen[0]["ua_products"] == ["claude-code"]
    assert "claudecode/tooluseid" in seen[0]["meta_keys"] and "user-agent" in seen[0]["header_names"]
    assert MARKER not in json.dumps(seen[0]) and token["access_token"] not in json.dumps(seen[0])


def test_a_logged_date_that_does_not_parse_is_the_log_tools_refusal():
    """``log_activity`` turns an impossible date into its own refusal: the parse's bare ``ValueError``
    would otherwise read as an error, now that only a ``Refused`` is a refusal."""
    result = _call("log_activity", {"sport": "run", "title": "Easy run", "date": "2026-02-30",
                                    "duration_minutes": 30})
    assert result.is_error and result.output == "ERROR: day is out of range for month"
    assert _only_row().outcome == "refused"
