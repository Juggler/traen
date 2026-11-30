"""The provider-neutral tool layer: schema derivation, descriptions, scoped handlers,
what a failed call tells its caller, and the two halves of the strict-mode transform."""

from __future__ import annotations

import datetime as dt
import inspect
import json

import anyio
import psycopg
import pytest
from pydantic import BaseModel, ConfigDict
from sqlalchemy.exc import IntegrityError, NoResultFound, OperationalError

from traen.app import tools as app_tools
from traen.app.mcp import toolspec
from traen.app.mcp.toolspec import (
    build_specs,
    description_for,
    input_model_for,
    schema_for,
    spec_for,
    tool_error_text,
    validated_arguments,
)
from traen.app.surface import NoSurfaceError, use_tool_caller
from traen.app.tools import iter_optional_tools, iter_tools, plan, reads
from traen.db.tenancy import provision_user, use_subject


def _spec(subject: str, name: str):
    (found,) = [s for s in build_specs(subject, caller="mcp", allow={name}) if s.name == name]
    return found


def test_schema_optional_vs_required():
    """The parameter contract, as the callable declares it.

    Replaces the old expectation that ``sports`` was an array of bare strings — the
    flattening ``_json_type`` did to every list, which is exactly what let a model
    send ``["kayak"]`` and only find out inside the tool (issue #201). The bounds and
    the default were dropped by the same mapper and are checked here for the same
    reason: the binders must advertise every bound the signature declares.
    """
    load = schema_for(reads.training_load)
    assert load["type"] == "object"
    assert load["properties"]["days"]["type"] == "integer"  # (+ the Field description)
    assert (load["properties"]["days"]["minimum"], load["properties"]["days"]["maximum"]) == (1, 730)
    assert load["properties"]["days"]["default"] == 90

    # `sports` is `list[ActivitySport] | None = None` — published as a plain array of a closed
    # vocabulary: at the top level an explicit null is the omitted argument (WORKLOG D203).
    sports = load["properties"]["sports"]
    assert "anyOf" not in sports and "default" not in sports and sports["type"] == "array"
    assert sports["items"]["enum"] == ["run", "bike", "swim", "strength", "other"]

    # Every param has a default, so nothing is required — which Pydantic expresses by
    # omitting `required` rather than emitting an empty one.
    assert "required" not in load

    # put_sessions writes a session from three things with no default — the reason on the
    # call, and on each item the document and the base_revision it is written against (#205).
    sessions = schema_for(plan.put_sessions)
    assert sessions["required"] == ["reason"]
    items = sessions["properties"]["items"]
    assert items["type"] == "array" and set(items["items"]["required"]) == {"session_yaml", "base_revision"}


def test_an_optional_top_level_null_is_published_as_omission():
    """An optional top-level parameter defaulting to None is published as its plain type: no
    null branch and no ``"default": null``, its own description kept (WORKLOG D203). An
    explicit null still validates, and reaches the tool as the None omission gives it."""
    from traen.app.tools import activities, interactions

    week = schema_for(reads.week_review)["properties"]["iso_week"]
    assert week == {"type": "string", "description": week["description"]} and "Omit" in week["description"]
    assert validated_arguments(reads.week_review, {"iso_week": None}) == {"iso_week": None}
    since = schema_for(interactions.list_interactions)["properties"]["since"]
    assert since["description"] and "anyOf" not in since and "default" not in since
    assert validated_arguments(interactions.list_interactions, {"since": None}) == {"since": None}

    # A parameter whose default is not None keeps it, and a required one stays required.
    assert schema_for(reads.training_load)["properties"]["days"]["default"] == 90
    assert "reason" in schema_for(plan.put_sessions)["required"]

    # A nested model's fields are left as Pydantic emits them: inside record_session_report's
    # report an explicit null clears a field, so the null stays published.
    report = schema_for(activities.record_session_report)["properties"]["report"]
    assert report["properties"]["notes"]["type"] == ["string", "null"]
    # ...and on a nested model Pydantic renders itself, the null branch and default stay.
    best = schema_for(_nested_tool)["properties"]["best"]
    assert "anyOf" not in best and best["type"] == "object"
    note = best["properties"]["note"]
    assert {"type": "null"} in note["anyOf"] and note["default"] is None
    assert validated_arguments(_nested_tool, {"best": {"note": None}})["best"].note is None


class _Nested(BaseModel):
    """A nested model whose field may be null."""

    model_config = ConfigDict(extra="forbid")

    note: str | None = None


def _nested_tool(best: _Nested | None = None, days: int | None = 7) -> dict:
    """A control tool: an optional nested model, and an optional parameter defaulting to 7."""
    return {}


def test_a_nullable_parameter_with_another_default_keeps_its_null():
    """Only a default of None makes an explicit null the omitted argument: ``days`` defaults
    to 7, so a null there is a different call and stays published."""
    days = schema_for(_nested_tool)["properties"]["days"]
    assert {"type": "null"} in days["anyOf"] and days["default"] == 7


def test_every_tool_gets_a_valid_schema():
    from jsonschema import Draft202012Validator

    for _name, fn in iter_tools():
        schema = schema_for(fn)
        assert schema["type"] == "object"
        assert set(schema.get("required", [])) <= set(schema["properties"])
        Draft202012Validator.check_schema(schema)


def test_every_optional_tool_builds_a_valid_spec():
    """An optional tool is unpublished but ready: publishing it is moving it into
    ``ALL_TOOLS``, so its schema, its description and its input contract hold now."""
    from jsonschema import Draft202012Validator

    optional = list(iter_optional_tools())
    assert optional and not {name for name, _ in optional} & {name for name, _ in iter_tools()}
    for name, fn in optional:
        spec = spec_for(name, fn, "alice@example.com", caller="mcp")
        schema = spec.json_schema
        assert spec.name == name and schema == schema_for(fn) and schema["type"] == "object", name
        assert set(schema.get("required", [])) <= set(schema["properties"]), name
        Draft202012Validator.check_schema(schema)
        assert schema["properties"].keys() == input_model_for(fn).model_fields.keys(), name
        assert spec.description == description_for(fn) == (inspect.getdoc(fn) or "").strip(), name
        assert spec.description != fn.__name__, name
        hints = app_tools.tool_annotations(fn)
        assert hints["readOnlyHint"] is (fn in app_tools._READ_ONLY), name
    # Building one names its surface, like every spec.
    with pytest.raises(NoSurfaceError):
        spec_for(*optional[0], "alice@example.com", caller="")


def test_handler_runs_scoped_to_its_subject():
    provision_user("alice@example.com")
    provision_user("bob@example.com")
    with use_subject("alice@example.com"), use_tool_caller("chat"):
        key = app_tools.log_activity("run", "Alice's easy run", dt.date.today().isoformat(), 40)["activity_key"]

    # The handler closes over the subject, not the ambient context — so a call made
    # with NO ambient subject still resolves to alice's athlete (RLS-scoped).
    handler_a = _spec("alice@example.com", "recent_activities").handler
    handler_b = _spec("bob@example.com", "recent_activities").handler

    out_a = json.loads(anyio.run(handler_a, {}).output)
    out_b = json.loads(anyio.run(handler_b, {}).output)
    assert key in out_a["activities"]
    assert key not in out_b["activities"]


def test_handler_surfaces_errors_without_crashing():
    provision_user("alice@example.com")
    handler = _spec("alice@example.com", "activity_detail").handler
    result = anyio.run(handler, {"activity_key": "no-such-activity"})
    assert result.is_error is True
    assert result.output.startswith("ERROR: ")


def test_a_handler_carries_the_subject_and_the_surface_it_was_built_with(monkeypatch):
    """The scope travels in the handler's closure, not ambient context: a call made
    with nothing ambient still runs as the subject and the surface the specs were built
    for."""
    from traen.app.surface import current_tool_caller
    from traen.db.tenancy import current_subject

    def probe_scope() -> dict:
        """What the handler set around the call."""
        return {"subject": current_subject(), "caller": current_tool_caller()}

    monkeypatch.setattr(app_tools, "ALL_TOOLS", [probe_scope])
    (spec,) = build_specs("alice@example.com", caller="mcp")
    assert json.loads(anyio.run(spec.handler, {}).output) == {"subject": "alice@example.com", "caller": "mcp"}


# ── what a call serves ──────────────────────────────────────────────────────


def test_a_result_is_served_as_utf8_not_escaped(monkeypatch):
    """Each non-ASCII character reaches Claude as written, not as a six-character escape
    (WORKLOG D203): through ``served_json`` and through a built handler."""
    value = {"header": "week 48 · run → 10 km", "words": ["søndag", 42]}
    text = toolspec.served_json(value)
    assert "·" in text and "→" in text and "ø" in text and "\\u" not in text
    assert json.loads(text) == value

    def unescaped() -> dict:
        """A value with three non-ASCII characters."""
        return value

    monkeypatch.setattr(app_tools, "ALL_TOOLS", [unescaped])
    (spec,) = build_specs("alice@example.com", caller="mcp")
    served = anyio.run(spec.handler, {}).output
    assert served == text and json.loads(served) == value


def test_a_lone_surrogate_is_served_escaped_and_still_parses():
    """A lone surrogate cannot be encoded as UTF-8, so the response would fail to serialise:
    the escaped form is served, which is ASCII and parses to the same value."""
    value = {"echo": "a\ud800b", "word": "ø"}
    text = toolspec.served_json(value)
    assert text.isascii() and "\\ud800" in text and "\\u00f8" in text
    text.encode("utf-8")
    assert json.loads(text) == value


# ── what a failed call tells its caller ──────────────────────────────────────

#: A libpq connection failure quotes the connection string, password included.
_DSN_TEXT = (
    'connection to server at "db.internal" (10.0.0.7), port 5432 failed: FATAL: password authentication '
    "failed for user \"traen\" (postgresql://traen:hunter2@db.internal:5432/traen)"
)
#: Any one of these in what the caller sees or the server logs is a piece of the DSN.
_DSN_FRAGMENTS = ("hunter2", "db.internal", "10.0.0.7", "postgresql://")


def _carries_the_dsn(value) -> bool:
    text = json.dumps(value, default=str) if not isinstance(value, str) else value
    return any(fragment in text for fragment in _DSN_FRAGMENTS)


class _Recorder:
    """Stands in for the module logger: what the handler logs server-side."""

    def __init__(self) -> None:
        self.events: list[tuple[str, dict]] = []

    def warning(self, event: str, **fields) -> None:
        self.events.append((event, fields))


@pytest.mark.parametrize("exc,expected", [
    # SQLAlchemy wraps the driver's exception; the driver's type is the specific one.
    (OperationalError("SELECT 1", None, psycopg.OperationalError(_DSN_TEXT)),
     "ERROR: database error (OperationalError)"),
    (IntegrityError("INSERT INTO users …", None,
                    psycopg.errors.UniqueViolation('duplicate key value violates unique constraint "users_pkey"')),
     "ERROR: database error (UniqueViolation, SQLSTATE 23505)"),
    # The driver's error raised bare — what the handler unwraps a wrapped one to — quoting
    # the DSN, and one quoting a table; and an ORM error with no driver underneath.
    (psycopg.OperationalError(_DSN_TEXT), "ERROR: database error (OperationalError)"),
    (psycopg.errors.InsufficientPrivilege("permission denied for table athletes"),
     "ERROR: database error (InsufficientPrivilege, SQLSTATE 42501)"),
    (NoResultFound("No row was found when one was required"), "ERROR: database error (NoResultFound)"),
])
def test_a_database_error_reaches_the_caller_as_its_type_and_sqlstate_only(monkeypatch, exc, expected):
    recorder = _Recorder()
    monkeypatch.setattr(toolspec, "logger", recorder)
    text = tool_error_text("training_load", exc)
    assert text == expected
    assert not _carries_the_dsn(text) and "users" not in text and "athletes" not in text
    # ...and it is logged server-side with the same facts and none of its text.
    [(event, fields)] = recorder.events
    assert event == "tool database error" and fields["tool"] == "training_load"
    assert fields["error_type"] == expected.split("(")[1].split(",")[0].rstrip(")")
    assert set(fields) == {"tool", "error_type", "sqlstate", "constraint"}
    assert not _carries_the_dsn(fields) and "permission denied" not in json.dumps(fields, default=str)


def test_a_domain_refusal_passes_through_as_written(monkeypatch):
    recorder = _Recorder()
    monkeypatch.setattr(toolspec, "logger", recorder)
    refusal = ValueError("no session s_0123456789 on file — read plan_week for the ids")
    assert tool_error_text("plan_session", refusal) == f"ERROR: {refusal}"
    assert recorder.events == []


def test_any_other_error_quoting_a_connection_string_is_withheld():
    """A settings error, say, that quotes the URL: its type reaches the caller, not the password."""
    text = tool_error_text("training_load", ValueError(f"invalid DATABASE_URL: {_DSN_TEXT}"))
    assert text == "ERROR: ValueError (message withheld: it quotes a connection string)"


def test_a_refusal_raised_while_handling_a_database_error_keeps_its_words():
    """The plan gate's BUSY and a write's CONFLICT are raised inside a database error's handler, so
    the database error is on their chain; the caller still reads the refusal and its recovery."""
    try:
        try:
            raise psycopg.errors.LockNotAvailable("canceling statement due to lock timeout")
        except psycopg.Error:
            raise ValueError("BUSY: another write is still running. Send the same call again.") from None
    except ValueError as refusal:
        assert tool_error_text("put_sessions", refusal) == f"ERROR: {refusal}"


def test_a_handler_hands_back_a_database_error_without_its_text(monkeypatch):
    """End to end through a built handler: the connection failure that quotes the
    DSN reaches the caller as its type alone, and the server log gets the same facts."""
    provision_user("alice@example.com")
    recorder = _Recorder()
    monkeypatch.setattr(toolspec, "logger", recorder)

    def unreachable(subject: str):
        raise OperationalError("SELECT users.athlete_id FROM users", None, psycopg.OperationalError(_DSN_TEXT))

    monkeypatch.setattr("traen.db.tenancy.resolve_athlete_id", unreachable)
    result = anyio.run(_spec("alice@example.com", "training_load").handler, {})
    assert result.is_error is True
    assert result.output == "ERROR: database error (OperationalError)"
    assert recorder.events == [("tool database error", {
        "tool": "training_load", "error_type": "OperationalError", "sqlstate": None, "constraint": None,
    })]


def test_tool_descriptions_carry_the_whole_docstring():
    """Regression: the adapter used to publish ``getdoc(fn).splitlines()[0]``, so
    every SDK agent (the coach chat and all four routines) saw a description cut
    at the first newline — usually mid-sentence — and the semantics that matter
    most unattended never arrived. /mcp clients saw the full docstring; the
    surface with nobody watching saw the least. One surface, one description."""
    for _name, fn in iter_tools():
        assert description_for(fn) == (inspect.getdoc(fn) or "").strip()

    # The specific rules that were being dropped mid-sentence. Compare with
    # whitespace collapsed — a docstring wraps where the line ends, and that is
    # not a property of the rule.
    def flat(fn) -> str:
        return " ".join(description_for(fn).split())

    assert "Only `remove` deletes" in flat(plan.put_sessions)


def test_schema_union_literal_and_description_fidelity():
    """declare_threshold's value is float | str (pace strings like '4:15/km') —
    the derived schema must keep the union, carry Field descriptions, and turn
    Literal params into enums, matching what Pydantic renders from the signature."""
    from traen.app.tools import thresholds

    schema = schema_for(thresholds.declare_threshold)
    value = schema["properties"]["value"]
    assert "anyOf" in value, "float|str union collapsed — pace strings become schema-invalid"
    types_in_union = {alt.get("type") for alt in value["anyOf"]}
    assert {"number", "string"} <= types_in_union

    described = [p for p in schema["properties"].values() if p.get("description")]
    assert described, "Field descriptions were dropped from the tool schema"


def test_allow_filters_the_spec_list():
    """``allow`` restricts the spec list: a tool that is not built is one no caller can
    reach (``/mcp`` builds the one a call names)."""
    provision_user("alice@example.com")
    names = {s.name for s in build_specs("alice@example.com", caller="mcp", allow={"training_load", "log_activity"})}
    assert names == {"training_load", "log_activity"}
    assert len(build_specs("alice@example.com", caller="mcp")) > len(names)


