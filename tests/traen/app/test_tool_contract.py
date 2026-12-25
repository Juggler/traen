"""One input contract — and it is the one the tools actually run on.

``/mcp`` publishes the registry's tools. Before issue #201 the surfaces published different
things: a FastMCP ``/mcp`` endpoint derived its schema from the annotated callable with
Pydantic, while ``toolspec._json_type`` re-derived one by hand — flattening every list to
``items: {"type": "string"}``, dropping every ``Field`` bound, and never constructing a
nested model — and then called ``fn(**args)`` with whatever dictionary the model had sent.

The consequences were not cosmetic. ``record_race_result`` accepted valid wire JSON for
its factors and died inside the tool on ``factor.model_dump()``; ``recent_activities``
accepted ``limit=0`` on one surface and rejected it on another; seven arrays advertised
an item type that was not theirs; 38 bounds were absent from one surface.

These tests hold the fix in place from both ends: what is *advertised* is the callable's
own signature, rendered by Pydantic, with every bound on it; and what the handler
*accepts* is that same contract, enforced before the callable — and therefore before any
write — runs. They hold the published tools and the optional ones alike
(``OPTIONAL_TOOLS``): publishing one is moving it into ``ALL_TOOLS``, so its contract
holds before that day. (The in-app agents' two binders, and the OpenAI strict dialect one
of them spoke, were deleted with the agents on 2026-10-29.)

``jsonschema`` is imported deliberately: it is what a schema means to a consumer, rather
than what traen believes it wrote. It ships with ``mcp``, so it is present wherever the
app is.
"""

from __future__ import annotations

import copy
import inspect
import json
import typing
from functools import lru_cache
from typing import Annotated, Any, Literal, get_args, get_origin

import anyio
import pytest
from jsonschema import Draft202012Validator
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError, WithJsonSchema

from traen.app import tools as app_tools
from traen.app.mcp.toolspec import (
    ToolSpec,
    _inline_defs,
    build_specs,
    input_model_for,
    schema_for,
    spec_for,
    validated_arguments,
)
from traen.app.tools import reads
from traen.db.context import use_athlete
from traen.db.models import RawActivity
from traen.db.session import open_session
from traen.db.tenancy import provision_user
from traen.schemas.plan_sessions import SessionPut, SessionRemoval
from traen.schemas.session_report import SessionReportPatch
from traen.schemas.strength import StrengthSetActual, StrengthSetEffort

SUBJECT = "contract@example.invalid"

#: The published tools, and every tool the contract holds: the published and the optional.
TOOLS: dict[str, Any] = dict(app_tools.iter_tools())
CONTRACT: dict[str, Any] = {**TOOLS, **dict(app_tools.iter_optional_tools())}


def _spec(name: str) -> ToolSpec:
    """The spec ``/mcp`` is built with — a tool call names its surface. An optional tool is
    built the way it would be the day it is published (``spec_for``)."""
    if name in TOOLS:
        (found,) = [s for s in build_specs(SUBJECT, caller="mcp", allow={name}) if s.name == name]
        return found
    return spec_for(name, CONTRACT[name], SUBJECT, caller="chat")


def _raw_activities() -> int:
    with use_athlete(provision_user(SUBJECT)), open_session() as s:
        return s.query(RawActivity).count()


@lru_cache(maxsize=1)
def _pydantic_schemas() -> dict[str, dict]:
    """Pydantic's own rendering of each callable's signature — ``TypeAdapter(fn)``, its
    call-schema path — independent of ``input_model_for``, which ``schema_for`` is built
    from.

    The reference must not share the model under test. Compared with the model it was
    generated from, ``schema_for`` would be checked only for its title pruning and
    ``$defs`` inlining: a regression in how the model is built from the signature
    (``include_extras`` dropped, and every ``Annotated`` bound with it) changes both sides
    alike and passes — 0 divergent tools, where this reference finds 107 of 115 (the agent
    design's phase 5 review, P5-03). Until 28 September 2026 FastMCP's ``/mcp`` rendering
    was the independent side."""
    return {name: TypeAdapter(fn).json_schema() for name, fn in CONTRACT.items()}


def _normalise(schema: Any, *, top: bool = True) -> Any:
    """A schema reduced to its MEANING.

    Neither key order nor the order of a ``required`` list is part of what a schema
    accepts, and neither is whether a nested model is written out inline or reached
    through ``$ref`` — so local refs are resolved on both sides before comparing.
    Titles are annotations, not constraints, and are dropped.

    ``properties``/``$defs`` are recursed as NAME maps, so a parameter that happens to be
    called ``required`` or ``title`` — both exist in this registry — is never mistaken
    for a keyword.
    """
    if top and isinstance(schema, dict):
        schema = _inline_defs(schema)
    if isinstance(schema, dict):
        out = {}
        for key, value in sorted(schema.items()):
            if key in ("properties", "$defs") and isinstance(value, dict):
                out[key] = {k: _normalise(v, top=False) for k, v in sorted(value.items())}
            elif key == "required" and isinstance(value, list):
                out[key] = sorted(value)
            elif key == "title":
                continue
            else:
                out[key] = _normalise(value, top=False)
        return out
    if isinstance(schema, list):
        return [_normalise(v, top=False) for v in schema]
    return schema


def _as_published(schema: dict) -> dict:
    """Pydantic's rendering with the one change ``/mcp`` makes to it at the top level: an
    optional parameter defaulting to None is published as its plain type, without its null
    branch and its ``"default": null`` (``toolspec._omitted_not_null``, WORKLOG D203), since there
    an explicit null and an omitted argument make the same call. Written out here rather than
    imported, so the reference does not share the code under test; every field below the top
    level is compared as Pydantic renders it."""
    out = copy.deepcopy(schema)
    required = set(out.get("required", ()))
    for name, prop in out.get("properties", {}).items():
        if name in required or "default" not in prop or prop["default"] is not None:
            continue
        del prop["default"]
        if "anyOf" in prop:
            kept = [branch for branch in prop.pop("anyOf") if branch.get("type") != "null"]
            if len(kept) == 1:
                prop.update({key: value for key, value in kept[0].items() if key not in prop})
            else:
                prop["anyOf"] = kept
    return out


def _object_nodes(schema: Any, path: tuple = ()) -> list[tuple[tuple, dict]]:
    """Every nested object subschema in a document, with the path that reaches it."""
    found: list[tuple[tuple, dict]] = []
    if isinstance(schema, dict):
        if path and isinstance(schema.get("properties"), dict):
            found.append((path, schema))
        for key, value in schema.items():
            found += _object_nodes(value, (*path, key))
    elif isinstance(schema, list):
        for i, value in enumerate(schema):
            found += _object_nodes(value, (*path, i))
    return found


def _at(document: Any, path: tuple) -> Any:
    for step in path:
        document = document[step]
    return document


def _validator(schema: dict, prop: str | None = None) -> Draft202012Validator:
    """A validator for a whole tool schema, or for one property of it with the
    document's ``$defs`` carried along so ``$ref`` still resolves."""
    if prop is None:
        return Draft202012Validator(schema)
    return Draft202012Validator({"$defs": schema.get("$defs", {}), **schema["properties"][prop]})


def _constraints(node: Any, path: str = "") -> set[str]:
    """Every value-constraining keyword in a schema, as ``path:keyword=value`` strings."""
    keywords = (
        "minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum", "multipleOf",
        "minLength", "maxLength", "pattern", "minItems", "maxItems", "uniqueItems",
    )
    found: set[str] = set()
    if isinstance(node, dict):
        for key, value in node.items():
            if key in keywords:
                found.add(f"{path}:{key}={value}")
            else:
                found |= _constraints(value, f"{path}/{key}")
    elif isinstance(node, list):
        for i, value in enumerate(node):
            found |= _constraints(value, f"{path}[{i}]")
    return found


# ── 1. the same contract on every surface ────────────────────────────────────


def test_every_registry_entry_publishes_its_own_signature():
    """#201 acceptance 1, for EVERY registry entry, by meaning: the schema a binder is
    handed is the one Pydantic renders from the annotated callable, its optional top-level
    nulls published as omission (:func:`_as_published`).

    The registry is the only source, so a divergence is a bug in the renderer rather
    than a choice. Comparing the whole schema (normalised for key/`required` order and
    titles) covers item types, enums, unions, bounds, defaults, requiredness and `$defs`
    in one go; every one is also a valid JSON Schema, and the spec a binder receives is
    that same schema.
    """
    rendered = _pydantic_schemas()
    specs = {s.name: s for s in build_specs(SUBJECT, caller="mcp")}
    assert len(rendered) == len(CONTRACT) and set(specs) == set(TOOLS)

    divergent = {
        name: (_normalise(schema_for(fn)), _as_published(_normalise(rendered[name])))
        for name, fn in CONTRACT.items()
        if _normalise(schema_for(fn)) != _as_published(_normalise(rendered[name]))
    }
    assert not divergent, "the published schema is not the signature's: " + json.dumps(
        {k: v for k, v in list(divergent.items())[:3]}, indent=2, default=str
    )[:4000]
    for name, fn in CONTRACT.items():
        Draft202012Validator.check_schema(schema_for(fn))
        assert _spec(name).json_schema == schema_for(fn), name


def test_every_bound_in_a_signature_survives_onto_the_binders():
    """#201: "38 individual minimum/maximum/length constraints present in MCP are absent
    from schema_for". Compared as a census against the signatures' own rendering, so the
    count cannot quietly shrink.

    The census has no floor of its own. It used to demand at least 38 bounds, so that it
    could not pass by finding none; but the MCP pivot shrinks the registry on purpose (the
    strength sets became a string, the plan writes' governance objects went), and a count
    of what the registry happens to hold would fail for that rather than for a lost bound.
    ``test_the_bound_census_finds_every_bound_on_a_control_tool`` holds the non-vacuity
    instead: the census finds every bound of a tool whose bounds are known."""
    rendered = _pydantic_schemas()
    mine = {name: _constraints(_normalise(schema_for(fn)), name) for name, fn in CONTRACT.items()}
    theirs = {name: _constraints(_as_published(_normalise(rendered[name])), name) for name in CONTRACT}
    assert mine == theirs


# ── controls: each census can fail (they stand in for floors on the registry's size) ──


class _ControlSet(BaseModel):
    """A nested model the way the registry writes one: bounded, and every optional field
    ``X | None``."""

    model_config = ConfigDict(extra="forbid")

    reps: Annotated[int, Field(ge=1, le=50)]
    load_kg: float | None = None
    note: Annotated[str | None, Field(max_length=40)] = None


def _control_tool(
    sets: Annotated[list[_ControlSet], Field(min_length=1, max_length=8)],
    best: _ControlSet | None = None,
) -> dict:
    """A control tool: a bounded array of nested objects, and an optional nested object."""
    return {}


def test_the_bound_census_finds_every_bound_on_a_control_tool():
    """Every bound of a tool whose bounds are known — top level and nested, in an array and
    behind an optional — is found on ``schema_for``'s rendering and on Pydantic's own."""
    mine = _constraints(_normalise(schema_for(_control_tool)), "control")
    assert mine == _constraints(_as_published(_normalise(TypeAdapter(_control_tool).json_schema())), "control")
    found = {constraint.rsplit(":", 1)[1] for constraint in mine}
    assert {"minItems=1", "maxItems=8", "minimum=1", "maximum=50", "maxLength=40"} <= found
    # The nested model's bounds are found where each use of it sits: in the array and in the option.
    assert sum(constraint.endswith(":maximum=50") for constraint in mine) == 2


# ── 2. real wire JSON for the seven arrays ───────────────────────────────────

#: The arrays #201 names on the tools the MCP pivot keeps (its health, capability and
#: race-result writes are unregistered), and the typed arrays added since, each with
#: wire-shaped JSON a model would really send, a payload that must be refused, the type
#: each item must become, and the tool's other required arguments:
#: (tool, parameter, valid, invalid, item type, rest). ``log_activity.strength_sets`` left this
#: list when it became one JSON string (the MCP pivot) and is back since the toolkit evaluation's
#: #4 made it an array of sets, each published with its fields and its required keys; a set's
#: vocabularies and bounds are the model's (section 7).
ARRAY_CASES = [
    ("training_load", "sports", ["run", "bike"], ["kayak"], str, {}),
    ("zone_distribution", "sports", ["swim"], ["padel"], str, {}),
    ("wellness", "metrics", ["overnight_hrv", "resting_hr"], ["vibes"], str, {}),
    # The session toolkit's statistics left this table with the MCP pivot: a statistic is
    # published as a string (the stat spec's object schema did not fit the definition
    # budget), so no schema can refuse an invented member — validation does, before the
    # tool runs. tests/traen/app/test_session_toolkit_tools.py holds that contract.
    # The session write's typed items and removals (the MCP pivot): each carries its own
    # token, and anything else on an item — the dropped governance fields included — is
    # refused on every surface.
    (
        "put_sessions",
        "items",
        [{"session_yaml": "id: s_0123456789", "base_revision": "new"},
         {"session_yaml": "id: s_0123456780", "base_revision": "s:s_0123456780@2", "allow_duplicate": True}],
        [{"session_yaml": "id: s_0123456789", "base_revision": "new", "evidence": []}],
        SessionPut,
        {"reason": "the test's own"},
    ),
    (
        "put_sessions",
        "remove",
        [{"session_id": "s_0123456789", "base_revision": "s:s_0123456789@1"}],
        [{"session_id": "s_0123456789"}],
        SessionRemoval,
        {"reason": "the test's own"},
    ),
    # A done set and one with the athlete's effort; a set that calls its reps by another name
    # is refused on every surface (the set object is closed, as the model is).
    (
        "log_activity",
        "strength_sets",
        [{"block_index": 0, "item_index": 0, "set_index": 1, "title": "Back squat", "status": "done",
          "mode": "reps", "load_unit": "kg", "load_semantics": "external", "side": "bilateral",
          "actual_reps": 8, "actual_load": 60.0},
         {"block_index": 0, "item_index": 0, "set_index": 2, "title": "Back squat", "status": "as_prescribed",
          "mode": "reps", "load_unit": "kg", "load_semantics": "external", "side": "bilateral",
          "actual_effort": {"mode": "rir", "value": 2}}],
        [{"block_index": 0, "item_index": 0, "set_index": 1, "title": "Back squat", "status": "done",
          "mode": "reps", "load_unit": "kg", "load_semantics": "external", "side": "bilateral", "reps": 8}],
        StrengthSetActual,
        {"sport": "strength", "title": "Gym", "date": "2026-09-01", "duration_minutes": 45},
    ),
]


@pytest.mark.parametrize("tool,param,valid,invalid,item_type,rest", ARRAY_CASES)
def test_array_item_contracts_agree_with_the_signature(tool, param, valid, invalid, item_type, rest):
    """#201 acceptance 2: real wire-shaped JSON for every affected array works/rejects
    consistently on the signature's own rendering and the schema ``/mcp`` publishes.

    Under the old mapper every one of these was ``items: {"type": "string"}``, so the
    four object arrays advertised a contract no valid call could satisfy and the three
    enum arrays advertised none at all.
    """
    spec = _spec(tool)
    surfaces = {"signature": _pydantic_schemas()[tool], "published": spec.json_schema}
    for surface, schema in surfaces.items():
        validator = _validator(schema, param)
        assert validator.is_valid(valid), f"{surface} rejected valid {tool}.{param}"
        assert not validator.is_valid(invalid), f"{surface} accepted invalid {tool}.{param}"


@pytest.mark.parametrize("tool,param,valid,invalid,item_type,rest", ARRAY_CASES)
def test_array_items_are_materialised_into_the_declared_type(tool, param, valid, invalid, item_type, rest):
    """#201 acceptance 3: nested objects arrive as the Pydantic instances the callable
    annotated — and an invalid item never reaches it at all."""
    fn = CONTRACT[tool]
    materialised = validated_arguments(fn, {**rest, param: valid})[param]
    assert [type(x) for x in materialised] == [item_type] * len(valid)
    with pytest.raises(ValidationError):
        validated_arguments(fn, {**rest, param: invalid})


# ── 3. the two executed reproductions from #201 ──────────────────────────────


def test_recent_activities_limit_zero_is_refused_by_its_bound():
    """#201's second reproduction: ``recent_activities(limit=0)`` succeeded through a
    ToolSpec handler although the published schema rejects it. Both bounds now come
    from the same place, and the handler enforces them."""
    provision_user(SUBJECT)
    handler = _spec("recent_activities").handler
    refused = anyio.run(handler, {"limit": 0})
    assert refused.is_error and "greater than or equal to 1" in refused.output
    assert not anyio.run(handler, {"limit": 20}).is_error
    assert anyio.run(handler, {"limit": 201}).is_error


# ── 4. invalid input cannot mutate state ─────────────────────────────────────


#: A valid ``log_activity`` call: the published write with a closed vocabulary.
_LOGGED = {"sport": "run", "title": "Easy run", "date": "2026-09-01", "duration_minutes": 40}


def test_an_invalid_enum_never_reaches_the_write():
    """#201 acceptance 3: invalid enum input cannot mutate state.

    ``log_activity``'s sport is a closed vocabulary; an adapter that passed the string
    through would write the row with whatever the model said.
    """
    provision_user(SUBJECT)
    result = anyio.run(_spec("log_activity").handler, {**_LOGGED, "sport": "kayak"})
    assert result.is_error and "invalid arguments for log_activity" in result.output
    assert _raw_activities() == 0


#: One performed set, in the format WP1's notes hand to the authoring contract, and the
#: strength log it is sent with.
_SET = {
    "block_index": 0, "item_index": 0, "set_index": 1, "title": "Back squat",
    "status": "done", "mode": "reps", "load_unit": "kg",
    "load_semantics": "external", "side": "bilateral",
    "actual_reps": 8, "actual_load": 60.0,
}
_STRENGTH = {"sport": "strength", "title": "Gym", "date": "2026-09-01", "duration_minutes": 45}


def test_strength_sets_are_an_array_the_set_model_validates():
    """``log_activity`` takes its strength sets as an array of objects (the toolkit evaluation's
    #4; from the MCP pivot until then, one JSON string no schema could check). The schema
    publishes each set compactly, built from ``StrengthSetActual``: every field with its JSON
    type, each closed vocabulary with its words (D315: they were in the authoring contract
    alone), the model's required ones required, the object closed; the whole model written out
    cost some 4 400 characters of schema in every conversation. The tool's contract validates
    every set against the model, so a bad set is refused before anything is written, and a good
    one is stored as that model."""
    from sqlalchemy import select

    from traen.db.models import ActivityResult

    spec = _spec("log_activity")
    prop = spec.json_schema["properties"]["strength_sets"]
    assert prop["type"] == "array" and "anyOf" not in prop  # a top-level null is the omitted argument
    items = prop["items"]
    assert set(items["properties"]) == set(StrengthSetActual.model_fields)
    assert set(items["required"]) == {n for n, f in StrengthSetActual.model_fields.items() if f.is_required()}
    assert items["additionalProperties"] is False
    # Every closed vocabulary of the model, its effort's nested one too, is published with its words.
    (effort,) = [b for b in items["properties"]["actual_effort"]["anyOf"] if b["type"] == "object"]
    for model, published in ((StrengthSetActual, items), (StrengthSetEffort, effort)):
        words = {name: list(get_args(field.annotation)) for name, field in model.model_fields.items()
                 if get_origin(field.annotation) is Literal}
        assert words and {n: p["enum"] for n, p in published["properties"].items() if "enum" in p} == words
    provision_user(SUBJECT)
    handler = spec.handler

    for bad, named in (
        ([{**_SET, "mode": "sideways"}], "mode"),
        ([_SET, _SET], "coordinates must be unique"),
        ({"block_index": 0}, "strength_sets"),
        (json.dumps([_SET]), "strength_sets"),  # JSON inside a string is not the shape any more
    ):
        refused = anyio.run(handler, {**_STRENGTH, "strength_sets": bad})
        assert refused.is_error and named in refused.output, refused.output
    assert _raw_activities() == 0

    logged = anyio.run(handler, {**_STRENGTH, "strength_sets": [_SET]})
    assert not logged.is_error, logged.output
    assert json.loads(logged.output)["strength_sets_count"] == 1
    with use_athlete(provision_user(SUBJECT)), open_session() as s:
        (stored,) = s.execute(select(ActivityResult.strength_sets)).scalar_one()
    assert StrengthSetActual.model_validate(stored) == StrengthSetActual.model_validate(_SET)
    # Strength sets on another sport are refused, as they were, an empty list included.
    for sets in ([_SET], []):
        other = anyio.run(handler, {**_STRENGTH, "sport": "run", "strength_sets": sets})
        assert other.is_error and "only valid when sport='strength'" in other.output


def test_an_undeclared_argument_is_refused_rather_than_ignored():
    provision_user(SUBJECT)
    result = anyio.run(_spec("log_activity").handler, {**_LOGGED, "urgency": "high"})
    assert result.is_error and "urgency" in result.output
    assert _raw_activities() == 0


def test_a_valid_call_still_reaches_the_tool():
    """The other side of the guard: validation refuses what is wrong and nothing else."""
    provision_user(SUBJECT)
    out = anyio.run(_spec("log_activity").handler, _LOGGED)
    assert not out.is_error, out.output
    assert json.loads(out.output)["activity_key"].startswith("man_")
    assert _raw_activities() == 1


def test_only_supplied_arguments_reach_the_callable():
    """A parameter the model omitted keeps its PYTHON default — the adapter must not
    substitute the schema's rendering of it."""
    assert validated_arguments(reads.training_load, {}) == {}
    assert validated_arguments(reads.training_load, {"days": 30}) == {"days": 30}
    # And the model coerces rather than guesses: an int arrives as an int.
    assert validated_arguments(reads.recent_activities, {"limit": 5}) == {"limit": 5}


# ── 6. the model IS the contract ─────────────────────────────────────────────


def test_the_schema_and_the_validator_are_the_same_object():
    """The property that makes the rest of this file hold: what a model is told and
    what the adapter enforces are two renderings of ONE Pydantic model, not two
    hand-maintained descriptions that agree today."""
    for _name, fn in CONTRACT.items():
        model = input_model_for(fn)
        assert model is input_model_for(fn)  # cached: one model per callable
        assert schema_for(fn)["properties"].keys() == model.model_fields.keys()
        assert schema_for(fn) is not schema_for(fn)  # ...but callers get their own copy


def test_a_schema_caller_cannot_poison_the_cache():
    """``schema_for`` hands out a fresh dict; a caller may edit what it gets."""
    mine = schema_for(reads.wellness)
    mine["properties"]["days"]["maximum"] = 1
    assert schema_for(reads.wellness)["properties"]["days"]["maximum"] == 365
    assert copy.deepcopy(mine) is not mine


# ── 7. a hand-written schema says what its model accepts ─────────────────────
#
# Where a parameter's schema is written by hand (``WithJsonSchema``: the toolkit evaluation's
# compact report, strength sets and list filters), nothing above can catch it drifting from
# the model that validates the call: ``schema_for`` and Pydantic's own rendering both return
# the hand-written schema, so they agree by construction. So each such parameter is held to
# samples, read the two ways a consumer reads them: through ``jsonschema`` (dates through its
# format checker), and through the tool's contract (``validated_arguments``, what ``/mcp`` runs).
#
# Every sample states what each side does. The contract between them: a value the model
# accepts, the schema accepts (the schema is never stricter, so a caller following it can make
# every valid call), except a top-level null where the parameter defaults to None, which the
# schema publishes as leaving the argument out, the same call (WORKLOG D203); a value of the
# wrong shape (an unknown or missing field, a wrong JSON type, no object at all) both refuse;
# and what the schema leaves to the model (a vocabulary, a bound, a rule across fields) is
# listed as such, so publishing one is a change this table sees.


def _hand_written(fn) -> set[str]:
    """The parameters of ``fn`` published by a hand-written schema (``WithJsonSchema`` on the
    parameter itself), which no rendering of their type stands behind."""
    hints = typing.get_type_hints(fn, include_extras=True)
    return {
        name for name, hint in hints.items()
        if any(isinstance(meta, WithJsonSchema) for meta in getattr(hint, "__metadata__", ()))
    }


#: A value of each JSON type that no field of the other types takes.
_WRONG_TYPE = {"integer": "seven", "number": "lots", "string": 3, "object": "hard", "boolean": "rested"}


def _report_samples() -> list[tuple[Any, bool, bool]]:
    """``(report, the schema accepts, the model accepts)``, per field of the patch: a value, the
    null that clears it, the wrong JSON type, and each bound passed by one. The ratings' scales
    and the effort label's words are published (#4, D308); the other bounds are the model's."""
    published_bounds = {"session_rpe", "feel", "gi_severity"}
    samples: list[tuple[Any, bool, bool]] = [({}, True, True)]
    for name, prop in SessionReportPatch.model_json_schema()["properties"].items():
        (value,) = [branch for branch in prop["anyOf"] if branch.get("type") != "null"]
        good = value.get("enum", [None])[0] or {
            "integer": value.get("minimum", 3), "number": 60.5, "string": "steady", "boolean": False,
        }[value["type"]]
        samples += [({name: good}, True, True), ({name: None}, True, True),
                    ({name: _WRONG_TYPE[value["type"]]}, False, False)]
        samples += [({name: value[bound] + step}, name not in published_bounds, False)
                    for bound, step in (("minimum", -1), ("maximum", 1)) if bound in value]
        if "maxLength" in value:
            samples.append(({name: "x" * (value["maxLength"] + 1)}, True, False))
        if "enum" in value:
            samples.append(({name: "steady"}, False, False))  # a word outside the vocabulary
    return [
        *samples,
        (dict.fromkeys(SessionReportPatch.model_fields), True, True),  # every field cleared at once
        ({"session_rpe": 7, "carbs_g": 60, "notes": "hot"}, True, True),
        ({"session_rpe": 7.5}, False, False),  # a rating is whole
        ({"rpe": 7}, False, False),  # not a report field
        ('{"session_rpe": 7}', False, False),  # JSON inside a string
        ([{"session_rpe": 7}], False, False),
    ]


def _strength_set_samples() -> list[tuple[Any, bool, bool]]:
    """``(strength_sets, the schema accepts, the model accepts)``: whole sets of each kind, every
    required field left out in turn, every field given the wrong JSON type and every closed
    vocabulary a word outside it (D315), then what the schema leaves to the model: a set's bounds
    and its rules across fields."""
    done = dict(_SET)
    prescribed = {k: v for k, v in done.items() if k not in ("actual_reps", "actual_load")}
    prescribed["status"] = "as_prescribed"
    timed = {"block_index": 1, "item_index": 0, "set_index": 1, "title": "Plank", "status": "done", "mode": "time",
             "load_unit": "bodyweight", "load_semantics": "bodyweight", "side": "bilateral", "actual_seconds": 45.0}
    rich = done | {"actual_effort": {"mode": "rpe", "value": 8.5}, "program_exercise_id": "ex-1", "notes": "solid"}
    every_null = prescribed | {name: None for name, f in StrengthSetActual.model_fields.items() if not f.is_required()}
    samples: list[tuple[Any, bool, bool]] = [
        (None, False, True), ([], True, True), ([done], True, True), ([prescribed], True, True),
        ([timed], True, True), ([rich], True, True), ([every_null], True, True),
        ([done, done | {"set_index": 2}], True, True),
    ]
    for name, prop in StrengthSetActual.model_json_schema()["properties"].items():
        if StrengthSetActual.model_fields[name].is_required():
            samples.append(([{k: v for k, v in done.items() if k != name}], False, False))
        branch = next(b for b in prop.get("anyOf", [prop]) if b.get("type") != "null")
        samples.append(([rich | {name: _WRONG_TYPE[branch.get("type", "object")]}], False, False))
    samples += [
        ([done | {"reps": 8}], False, False),  # a field the set does not have
        ([rich | {"actual_effort": {"mode": "rpe"}}], False, False),
        ([rich | {"actual_effort": {"mode": "rpe", "value": 8, "scale": 10}}], False, False),
        (json.dumps([done]), False, False), (done, False, False), ([[done]], False, False),
        ([json.dumps(done)], False, False),
    ]
    samples += [([one], False, False) for one in (
        done | {"mode": "sideways"}, done | {"status": "completed"}, done | {"load_unit": "stone"},
        done | {"load_semantics": "added"}, done | {"side": "both"},
        rich | {"actual_effort": {"mode": "borg", "value": 8}},
    )]
    model_only = [
        done | {"block_index": -1}, done | {"set_index": 0}, done | {"title": ""}, done | {"title": "x" * 121},
        done | {"actual_reps": 1001}, done | {"actual_load": 2000.5},
        rich | {"actual_effort": {"mode": "rpe", "value": 11}}, rich | {"actual_effort": {"mode": "rpe", "value": 7.3}},
        done | {"notes": "x" * 501}, done | {"program_exercise_id": "x" * 121},
        {k: v for k, v in done.items() if k != "actual_reps"},  # a done reps set without its reps
        prescribed | {"status": "skipped", "actual_load": 60.0},  # a skipped set carrying a load
        done | {"load_semantics": "bodyweight"},  # kg is external load
        done | {"actual_seconds": 30.0},  # a reps set with seconds
    ]
    return samples + [([one], True, False) for one in model_only]


_DAYS = [("2026-08-19", True, True), (None, False, True), ("19 August", False, False),
         ("2026-02-30", False, False), (20260819, False, False)]

#: (tool, parameter) -> (the tool's other arguments, its samples).
_AGREEMENT_CASES: dict[tuple[str, str], tuple[dict, Any]] = {
    ("record_session_report", "report"): ({"activity_key": "21900000601"}, _report_samples),
    ("log_activity", "strength_sets"): (
        {"sport": "strength", "title": "Gym", "date": "2026-09-01", "duration_minutes": 45}, _strength_set_samples,
    ),
    ("recent_activities", "since"): ({}, lambda: _DAYS),
    ("recent_activities", "until"): ({}, lambda: _DAYS),
    ("recent_activities", "sport"): ({}, lambda: [
        *[(word, True, True) for word in ("run", "bike", "swim", "strength", "other")],
        (None, False, True), ("ride", False, False), ("Run", False, False), (1, False, False),
    ]),
    ("recent_activities", "title"): ({}, lambda: [
        ("FTP", True, True), ("50% ftp_x", True, True), ("", True, True), (None, False, True), (5, False, False),
    ]),
}


def _control_open_tool(
    sets: Annotated[list[_ControlSet], WithJsonSchema({"items": {"type": "object"}, "type": "array"})],
) -> dict:
    """A control tool whose hand-written schema leaves its set objects open."""
    return {}


def test_every_hand_written_schema_is_held_to_samples():
    """The census: every parameter in the contract published by a hand-written schema has its
    samples here, so a new one cannot ship unchecked. It finds a control tool's first."""
    assert _hand_written(_control_open_tool) == {"sets"} and _hand_written(_control_tool) == set()
    found = {(name, param) for name, fn in CONTRACT.items() for param in _hand_written(fn)}
    assert found == set(_AGREEMENT_CASES)


@pytest.mark.parametrize(("tool", "param"), sorted(_AGREEMENT_CASES))
def test_a_hand_written_schema_agrees_with_the_model_it_publishes(tool, param):
    rest, samples = _AGREEMENT_CASES[(tool, param)]
    cases = samples()
    # The table keeps the contract itself: no value the model takes is one the schema refuses,
    # but the null of an optional top-level parameter defaulting to None, which the schema
    # publishes as the omitted argument (a required parameter's null is held like any value).
    omitted = inspect.signature(CONTRACT[tool]).parameters[param].default is None
    assert all(schema_ok for value, schema_ok, model_ok in cases if model_ok and not (value is None and omitted))
    assert {model_ok for _, _, model_ok in cases} == {True, False}
    published = Draft202012Validator(
        schema_for(CONTRACT[tool])["properties"][param], format_checker=Draft202012Validator.FORMAT_CHECKER,
    )
    disagreements = []
    for value, schema_ok, model_ok in cases:
        try:
            validated_arguments(CONTRACT[tool], {**rest, param: value})
            accepted = True
        except ValidationError:
            accepted = False
        if (published.is_valid(value), accepted) != (schema_ok, model_ok):
            disagreements.append(
                f"{json.dumps(value, default=str)[:160]}: schema {published.is_valid(value)} (expected {schema_ok}), "
                f"model {accepted} (expected {model_ok})"
            )
    assert not disagreements, f"{tool}.{param}:\n" + "\n".join(disagreements)


@pytest.mark.parametrize("name", ["put_sessions", "plan_revert"])
def test_a_plan_writes_reason_is_capped_in_the_published_schema(name):
    """A reason is stored word for word with every revision a write cuts: the plan writes
    bound it at ``MAX_REASON_CHARS``, in the schema the athlete's Claude reads and in the
    validation the call meets."""
    from traen.app.tools.plan import MAX_REASON_CHARS

    fn = CONTRACT[name]
    assert schema_for(fn)["properties"]["reason"]["maxLength"] == MAX_REASON_CHARS == 2_000
    validated_arguments(fn, {"reason": "x" * MAX_REASON_CHARS})
    with pytest.raises(ValidationError, match="at most 2000 characters"):
        validated_arguments(fn, {"reason": "x" * (MAX_REASON_CHARS + 1)})
