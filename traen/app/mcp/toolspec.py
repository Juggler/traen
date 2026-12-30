"""One description of traen's tools: the contract ``/mcp`` publishes and enforces.

Deriving a JSON Schema from a signature, taking the whole docstring as the description,
scoping the call to a subject: this module owns all of it, and returns a
:class:`ToolExecutionResult` that the MCP server (``traen.app.mcp``) turns into its
``CallToolResult``.

**The contract is the annotated callable, and nothing else.** A tool's signature —
its ``Annotated[..., Field(...)]`` types, its Literal vocabularies, its nested Pydantic
models, its bounds and its defaults — is rendered into a Pydantic model
(:func:`input_model_for`) that does *both* jobs: it generates the published JSON Schema
(:func:`schema_for`) and it validates and materialises the JSON a caller sends
(:func:`validated_arguments`) before the callable runs, so what is published is what is
enforced; ``tests/traen/app/test_tool_contract.py`` holds every registry entry to it.

This replaced a hand-rolled annotation→JSON mapper that flattened every list to
``items: {"type": "string"}``, dropped every ``Field`` bound, and handed the callable
whatever dictionary arrived (issue #201). Deriving the schema from the same object that
validates the input is what makes those failures impossible rather than merely fixed.

**Every call names its surface.** A spec is built for a named calling surface
(``build_specs(caller=…)``: ``mcp``) and its handler carries it, so every write names its
author; there is no call without one.

**Every call is recorded.** The handler writes one ``tool_calls`` row per call, failing open
(``traen.app.mcp.calls``): the tool, its outcome (and a refusal's code), its duration, the surface
and the client.
"""

from __future__ import annotations

import copy
import inspect
import json
import time
import typing
from collections.abc import Awaitable, Callable
from functools import lru_cache
from typing import Any

import anyio
import psycopg
import structlog
from pydantic import BaseModel, ConfigDict, ValidationError, create_model
from pydantic.json_schema import GenerateJsonSchema
from sqlalchemy.exc import SQLAlchemyError

from traen.app import tools as app_tools
from traen.app.mcp.calls import (
    INVALID_ARGUMENTS,
    CallClient,
    Outcome,
    database_unreachable,
    outcome_of,
    record_call,
    refusal_code_of,
)
from traen.app.surface import NoSurfaceError, use_tool_caller
from traen.db.errors import database_error, error_fields, message_text, safe_text
from traen.db.tenancy import use_subject
from traen.refusal import CodedRefused
from traen.schemas.storable import CANNOT_BE_STORED, all_storable

logger = structlog.get_logger(__name__)

class ToolExecutionResult(BaseModel):
    """What a traen tool call produced.

    ``output`` is already-serialised text (the tools return JSON), because that is what
    the MCP server sends and re-parsing it here would only add a failure mode.
    """

    model_config = ConfigDict(frozen=True)

    output: str
    is_error: bool = False


class ToolSpec(BaseModel):
    """One tool as ``/mcp`` publishes and runs it."""

    model_config = ConfigDict(arbitrary_types_allowed=True, frozen=True)

    name: str
    description: str  # the WHOLE docstring
    json_schema: dict[str, Any]
    handler: Callable[[dict[str, Any]], Awaitable[ToolExecutionResult]]


class _NoFieldTitles(GenerateJsonSchema):
    """Generate schemas without the per-field ``title`` Pydantic infers from the name.

    A title derived from the property name tells a model nothing it cannot read off the
    key, and every property is re-sent in every conversation the athlete's Claude holds.
    """

    def field_title_should_be_set(self, schema: Any) -> bool:
        return False


@lru_cache(maxsize=None)
def input_model_for(fn: Callable) -> type[BaseModel]:
    """The Pydantic model for ``fn``'s arguments — the canonical tool input contract.

    Built from the signature's resolved annotations, so it carries exactly what the
    callable declares: nested models, Literal vocabularies, unions, ``Field`` bounds and
    descriptions, and which parameters have a default. ``extra="forbid"`` is what makes
    an undeclared argument a rejection rather than a silently ignored key.

    Cached per callable: the registry is a fixed set of module-level functions, and
    ``build_specs`` runs on every tool call.
    """
    # include_extras keeps Annotated[...] wrappers so Field bounds and descriptions
    # reach both the schema and the validator.
    hints = typing.get_type_hints(fn, include_extras=True)
    fields: dict[str, Any] = {}
    for name, param in inspect.signature(fn).parameters.items():
        if param.kind in (param.VAR_POSITIONAL, param.VAR_KEYWORD):
            raise ValueError(f"{fn.__name__} takes *args/**kwargs — a tool's contract must be explicit")
        annotation = hints.get(name, param.annotation)
        if annotation is inspect.Parameter.empty:
            raise ValueError(f"{fn.__name__}.{name} has no annotation — a tool's contract must be typed")
        default = ... if param.default is inspect.Parameter.empty else param.default
        fields[name] = (annotation, default)
    return create_model(fn.__name__, __config__=ConfigDict(extra="forbid"), **fields)


def _defs_are_recursive(defs: dict[str, Any]) -> bool:
    """Whether any definition references itself, directly or through another."""

    def refs(node: Any) -> set[str]:
        if isinstance(node, dict):
            found = set()
            ref = node.get("$ref")
            if isinstance(ref, str) and ref.startswith("#/$defs/"):
                found.add(ref.rsplit("/", 1)[-1])
            for value in node.values():
                found |= refs(value)
            return found
        if isinstance(node, list):
            return set().union(*(refs(v) for v in node)) if node else set()
        return set()

    edges = {name: refs(body) & defs.keys() for name, body in defs.items()}
    reachable = {name: set(targets) for name, targets in edges.items()}
    for _ in range(len(defs)):  # transitive closure; the graph is tiny
        for name, targets in reachable.items():
            reachable[name] = targets | set().union(*(edges[t] for t in targets), set())
    return any(name in targets for name, targets in reachable.items())


def _inline_defs(schema: dict[str, Any]) -> dict[str, Any]:
    """Resolve local ``$ref``s so a tool's schema is self-contained.

    It keeps traen off the question of whether a given client resolves ``$ref`` inside a
    tool schema, which is not a question worth discovering in production.

    A recursive definition cannot be inlined at all, so the ``$defs`` form is kept for
    one.
    """
    defs = schema.get("$defs")
    if not defs or _defs_are_recursive(defs):
        return schema

    def resolve(node: Any) -> Any:
        if isinstance(node, dict):
            ref = node.get("$ref")
            if isinstance(ref, str) and ref.startswith("#/$defs/"):
                target = resolve(defs[ref.rsplit("/", 1)[-1]])
                # Sibling keywords override the definition's, as `$ref` merging goes.
                return {**target, **{k: resolve(v) for k, v in node.items() if k != "$ref"}}
            return {k: resolve(v) for k, v in node.items()}
        if isinstance(node, list):
            return [resolve(v) for v in node]
        return node

    return {k: resolve(v) for k, v in schema.items() if k != "$defs"}


def _omitted_not_null(schema: dict[str, Any]) -> dict[str, Any]:
    """Publish each optional top-level parameter whose default is None as its plain type.

    Such a parameter loses its ``"default": null`` and the ``{"type": "null"}`` branch of its
    ``anyOf``; when one branch remains it is merged into the property, whose own keywords (its
    description first) win. At the top level an explicit null and an omitted argument make the
    same call: :func:`validated_arguments` passes only the arguments sent, and each such
    parameter's Python default is None, so the callable sees None either way (no published tool
    uses another sentinel). The null branch told a caller nothing it could not do by leaving
    the argument out, and cost some 45 characters a parameter in every conversation (WORKLOG
    D203; E-A112: no source documents a difference between the two forms).

    A required parameter keeps its null, and so does every field below the top level: inside a
    nested model an explicit null can mean something omission does not: it clears a field of
    ``record_session_report``'s report (``SessionReportPatch`` reads ``model_fields_set``, as the
    dashboard's ``StrengthCompletionLog`` does). Validation is unchanged: the input model still
    accepts an explicit null.
    """
    required = set(schema.get("required", ()))
    for name, prop in schema.get("properties", {}).items():
        if name in required or prop.get("default", ...) is not None:
            continue
        own = {key: value for key, value in prop.items() if key not in ("default", "anyOf")}
        if "anyOf" not in prop:
            schema["properties"][name] = own
            continue
        branches = [branch for branch in prop["anyOf"] if branch != {"type": "null"}]
        if not branches:
            continue
        schema["properties"][name] = {**branches[0], **own} if len(branches) == 1 else {**own, "anyOf": branches}
    return schema


def schema_of(model: type[BaseModel]) -> dict[str, Any]:
    """The JSON Schema a model sees for a tool whose input is ``model``: :func:`schema_for` for a
    tool that is a function, and the coach chat's own tools (``traen.chat.tools``) directly."""
    schema = model.model_json_schema(schema_generator=_NoFieldTitles)
    # What the field-level hook cannot reach: the model's own title and docstring (the tool's name
    # and description, already carried by the spec) and one title per nested model in ``$defs``.
    schema.pop("title", None)
    schema.pop("description", None)
    for definition in schema.get("$defs", {}).values():
        definition.pop("title", None)
    return _omitted_not_null(_inline_defs(schema))


@lru_cache(maxsize=None)
def _pristine_schema(fn: Callable) -> dict[str, Any]:
    return schema_of(input_model_for(fn))


def schema_for(fn: Callable) -> dict[str, Any]:
    """The JSON Schema a model sees for ``fn`` — recursive, bounded, and enumerated.

    Generated from :func:`input_model_for`, so it is the same object that validates the
    call: a nested model is written out in place (see :func:`_inline_defs`), ``Literal``
    becomes ``enum``, ``Field(ge=…)`` becomes ``minimum``, and a parameter with a default is
    absent from ``required`` and carries its ``default``, except a default of None. An
    optional top-level ``X | None`` defaulting to None is published as plain ``X``, since
    there an explicit null and an omitted argument make the same call
    (:func:`_omitted_not_null`); a required one, and every nested field, stays a nullable
    ``anyOf``, as Pydantic emits it. ``required`` is omitted entirely when nothing is
    required, which is what Pydantic emits.

    Returns a fresh dict: a caller may edit what it gets.
    """
    return copy.deepcopy(_pristine_schema(fn))


def validated_arguments(fn: Callable, args: dict[str, Any]) -> dict[str, Any]:
    """The JSON a caller sent, validated and materialised into ``fn``'s own types.

    The execution half of the contract :func:`schema_for` advertises. Enums, bounds and
    requiredness are enforced here rather than hoped for, an undeclared argument is
    refused, and a nested object arrives as the Pydantic model the callable annotated —
    which was the difference between the retired ``record_race_result`` recording a debrief
    and dying on ``factor.model_dump()`` half-way through.

    Only the arguments the caller actually supplied are returned, so a parameter the
    model omitted keeps its **Python** default rather than being passed the schema's
    rendering of it. Raises :class:`pydantic.ValidationError`, before the callable — and
    therefore before any side effect — runs.
    """
    validated = input_model_for(fn).model_validate(args)
    return {name: getattr(validated, name) for name in validated.model_fields_set}


def description_for(fn: Callable) -> str:
    """The tool description a model sees — the full docstring (dedented by ``getdoc``).
    Falls back to the name.

    This used to be ``splitlines()[0]``, which cut most descriptions mid-sentence and
    silently dropped the semantics that matter most. One surface, one description: fix it
    here, say it once.
    """
    return (inspect.getdoc(fn) or fn.__name__).strip()


def tool_error_text(name: str, exc: Exception) -> str:
    """What a failed tool call tells its caller.

    A domain refusal is written for the caller — "no session s_… on file", "a stale
    base_revision" — and passes through as it is. A database error is not: its text is
    the driver's, and libpq quotes the connection string (password included) into a
    connection failure, while a constraint error quotes the row it refused. So an
    SQLAlchemy or psycopg error reaches the caller as its type and SQLSTATE only, and is
    logged here, server-side, with the same two facts and nothing of its text.

    Any other error is read alone, through ``message_text``: withheld only when it quotes a
    connection string. Not ``safe_text``, which reads the chain: a refusal raised while
    handling a database error (``PlanWriteConflict``, the plan gate's ``BUSY``) would become
    that error's type and lose the recovery it tells the caller. The caller never sees the chain.
    """
    if not isinstance(exc, (SQLAlchemyError, psycopg.Error)):
        return f"ERROR: {message_text(exc)}"
    kind, sqlstate = error_fields(exc)
    diag = getattr(database_error(exc), "diag", None)
    logger.warning("tool database error", tool=name, error_type=kind, sqlstate=sqlstate,
                   constraint=getattr(diag, "constraint_name", None))
    return f"ERROR: {safe_text(exc)}"


def served_json(value: Any) -> str:
    """A tool's value as the text ``/mcp`` serves: JSON with every character as written.

    ``ensure_ascii=False``, because the escaped form costs Claude six characters for each
    non-ASCII one (``·`` as ``\\u00b7``, ``→`` as ``\\u2192``, ``ø`` as ``\\u00f8``): a few hundred
    on one ``plan_brief``, and the athlete's own words reached Claude escaped. No source measures
    the escaped against the raw form, and the raw form has no known downside (WORKLOG D203,
    E-A110). The response carries the text as UTF-8 either way.

    The fallback: a lone surrogate cannot be encoded as UTF-8, so the SDK's serialisation of the
    response would fail on it. The tool boundary refuses one in an argument (``all_storable``)
    and Postgres stores none, but a value built otherwise could hold one; then the escaped form
    is served, which is ASCII and parses to the same value.
    """
    text = json.dumps(value, default=str, ensure_ascii=False)
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        return json.dumps(value, default=str)
    return text


def _make_handler(
    fn: Callable, name: str, subject: str, caller: str, client: CallClient | None = None,
) -> Callable:
    """Wrap a sync tool callable as an async handler, scoped to ``subject`` and stamped
    with the calling surface.

    An argument holding a string that cannot be stored, at any depth, is refused first (``FORMAT``):
    stored, a NUL breaks every later read of it, and refused by Postgres it puts the text in its log.
    Then the arguments are validated against the tool's own contract, on the event loop and
    before the worker thread is entered, so malformed input is refused without the tool —
    and therefore without a session, a revision or a write — ever starting.

    The scope is captured in the closure rather than relying on ambient contextvar
    propagation, so the tool resolves to the right athlete however the server schedules
    the call. The sync core runs off the event loop via ``anyio.to_thread``.

    Every call is recorded (``traen.app.mcp.calls``): after the tool has finished, in the
    same worker thread and its own session, failing open. ``name`` is the registry's, so a
    call of a tool traen does not have never reaches here and records nothing.
    """

    client = client or CallClient()  # no client: both client fields NULL

    def _record(outcome: Outcome, started: float, refusal_code: str | None = None) -> None:
        record_call(subject, tool=name, caller=caller, outcome=outcome, client=client, refusal_code=refusal_code,
                    duration_ms=round((time.perf_counter() - started) * 1000))

    async def handler(args: dict[str, Any]) -> ToolExecutionResult:
        started = time.perf_counter()
        if not all_storable(args):
            unstorable = CodedRefused("FORMAT", f"an argument holds {CANNOT_BE_STORED}. Nothing was written.")
            await anyio.to_thread.run_sync(_record, "refused", started, refusal_code_of(unstorable))
            return ToolExecutionResult(output=f"ERROR: {unstorable}", is_error=True)
        try:
            kwargs = validated_arguments(fn, args)
        except ValidationError as exc:
            await anyio.to_thread.run_sync(_record, "refused", started, INVALID_ARGUMENTS)
            return ToolExecutionResult(output=f"ERROR: invalid arguments for {name}: {exc}", is_error=True)

        def _call() -> ToolExecutionResult:
            outcome: Outcome = "error"
            code: str | None = None
            record = True
            try:
                try:
                    with use_subject(subject), use_tool_caller(caller):
                        value = fn(**kwargs)
                except Exception as exc:  # surface the error to the caller, don't crash the server
                    # The answer first; the classification after it never raises (outcome_of,
                    # refusal_code_of).
                    answer = ToolExecutionResult(output=tool_error_text(name, exc), is_error=True)
                    outcome = outcome_of(exc)
                    code = refusal_code_of(exc)
                    # The database is unreachable: a record would only fail again, after the
                    # caller has waited for it a second time.
                    record = not database_unreachable(exc)
                    return answer
                result = ToolExecutionResult(output=served_json(value))
                outcome = "ok"
                return result
            finally:
                if record:
                    _record(outcome, started, code)

        return await anyio.to_thread.run_sync(_call)

    return handler


def build_specs(
    subject: str,
    *,
    caller: str,
    allow: set[str] | None = None,
    client: CallClient | None = None,
) -> list[ToolSpec]:
    """Every published tool as a :class:`ToolSpec`, scoped to ``subject`` and made by
    ``caller`` — the calling surface (``mcp``). A tool call with no surface is refused
    (:class:`traen.app.surface.NoSurfaceError`): every write names its author.

    ``allow`` restricts the list — ``/mcp`` passes the one name a call asked for. ``None``
    means the whole registry. ``client`` is who called, as the call record keeps it
    (``/mcp`` passes the token's client reference and the client's family); none, NULLs.
    """
    if not caller:
        raise NoSurfaceError("build_specs")
    return [
        spec_for(name, fn, subject, caller=caller, client=client)
        for name, fn in app_tools.iter_tools()
        if allow is None or name in allow
    ]


def spec_for(name: str, fn: Callable, subject: str, *, caller: str, client: CallClient | None = None) -> ToolSpec:
    """One tool as a :class:`ToolSpec` — what :func:`build_specs` builds for each
    published tool, and what an optional one (``OPTIONAL_TOOLS``) would be built as the
    day it is published."""
    if not caller:
        raise NoSurfaceError("spec_for")
    return ToolSpec(
        name=name,
        description=description_for(fn),
        json_schema=schema_for(fn),
        handler=_make_handler(fn, name, subject, caller, client or CallClient()),
    )
