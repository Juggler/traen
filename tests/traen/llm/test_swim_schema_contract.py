"""The constrained-decoding schema contract.

Two halves, and the split matters:

- The **offline budget** runs in CI. Constrained decoding compiles the schema
  into a grammar, and that compilation has limits the SDK cannot tell you about
  locally — a schema that validates perfectly still earns HTTP 400 ``Schema is
  too complex`` or ``Grammar compilation timed out``. Every unit test here can
  pass against a fake client while the real endpoint refuses every request, which
  is exactly how a transport shipped that could not parse anything. So the shape
  of the schema is bounded here, cheaply, as a proxy.
- The **live check** is the real contract and needs a key. It is the only thing
  that actually answers "will the endpoint accept this", so it is marked
  ``live`` and excluded from the default run rather than silently skipped and
  forgotten:

      uv run pytest tests/traen/llm/test_swim_schema_contract.py -m live

Anthropic documents two explicit complexity ceilings across structured schemas:
24 optional parameters and 16 union-typed parameters. It also says each optional
parameter roughly doubles part of the grammar state space and recommends making
defaultable fields required. This extraction schema therefore keeps both counts
at zero; absence is represented by documented sentinel values and normalised at
the domain boundary.

https://platform.claude.com/docs/en/build-with-claude/structured-outputs#schema-complexity-limits
"""

from __future__ import annotations

import json

import pytest
from anthropic.lib._parse._transform import transform_schema

from traen.llm.swim_parse import ParsedSwimReport

MAX_SCHEMA_BYTES = 6_000
MAX_ENUMS = 10
MAX_ENUM_MEMBERS = 55
MAX_OPTIONAL_PARAMETERS = 0
MAX_UNION_PARAMETERS = 0


def _shape(node, acc=None):
    acc = acc if acc is not None else {
        "enums": 0,
        "enum_members": 0,
        "optional_parameters": 0,
        "union_parameters": 0,
    }
    if isinstance(node, dict):
        if "enum" in node:
            acc["enums"] += 1
            acc["enum_members"] += len(node["enum"])
        if node.get("type") == "object" and "properties" in node:
            acc["optional_parameters"] += len(
                set(node["properties"]) - set(node.get("required", []))
            )
        if "anyOf" in node or isinstance(node.get("type"), list):
            acc["union_parameters"] += 1
        for value in node.values():
            _shape(value, acc)
    elif isinstance(node, list):
        for value in node:
            _shape(value, acc)
    return acc


@pytest.fixture(scope="module")
def schema() -> dict:
    return transform_schema(ParsedSwimReport.model_json_schema())


def test_schema_stays_within_the_grammar_budget(schema):
    shape = _shape(schema)
    assert len(json.dumps(schema)) <= MAX_SCHEMA_BYTES, "schema grew past the grammar budget"
    assert shape["enums"] <= MAX_ENUMS, shape
    assert shape["enum_members"] <= MAX_ENUM_MEMBERS, shape
    assert shape["optional_parameters"] <= MAX_OPTIONAL_PARAMETERS, shape
    assert shape["union_parameters"] <= MAX_UNION_PARAMETERS, shape


def test_the_model_cannot_raise_gate_owned_flag_codes(schema):
    """A model able to emit OVERRUNS_ENVELOPE could assert a deterministic
    finding it never computed — and every gate code it carries is also grammar
    the compiler has to chew through."""
    codes = set(schema["$defs"]["ParsedFlag"]["properties"]["code"]["enum"])
    assert codes == {
        "AMBIGUOUS_REPEAT_NESTING",
        "AMBIGUOUS_INTENSITY_PATTERN",
        "UNKNOWN_TERM",
        "UNIT_AMBIGUOUS",
    }
    assert "severity" not in schema["$defs"]["ParsedFlag"]["properties"]


def test_what_is_missing_is_transcribed_in_required_fields(schema):
    """WP13: a count left to a word, a stated total distance and breaks without a
    length are recorded with sentinels, like every other absence — never as
    optional fields, which the grammar pays for."""
    sets = schema["$defs"]["ParsedSwimSet"]
    assert "count_word" in sets["required"]
    assert set(sets["properties"]["count_word"]["enum"]) == {"none", "few", "some", "many"}
    assert {"total_distance_m", "breaks"} <= set(schema["required"])


def test_every_object_is_closed(schema):
    """Structured outputs reject an open object; a nested one is easy to miss."""
    def walk(node, path="$"):
        if isinstance(node, dict):
            if node.get("type") == "object" and "properties" in node:
                assert node.get("additionalProperties") is False, f"{path} is open"
            for key, value in node.items():
                walk(value, f"{path}.{key}")
        elif isinstance(node, list):
            for i, value in enumerate(node):
                walk(value, f"{path}[{i}]")

    walk(schema)


@pytest.mark.live
@pytest.mark.anyio
async def test_the_real_endpoint_compiles_the_schema():
    """The contract the offline budget only approximates.

    Asserts nothing about parse *quality* — only that generation constrained by
    this schema reaches the model at all on the configured tier.
    """
    from traen.config import get_settings
    from traen.llm.swim_parse import parse_swim_report

    settings = get_settings()
    report = await parse_swim_report(
        "30 min\n200 warm up\n4x100 on 2:00\n100 easy",
        subject=settings.dev_subject or "eval@local",
        css_seconds_per_100m=90.0,
        samples=1,
    )
    assert report.sets, "endpoint accepted the schema but returned no sets"
