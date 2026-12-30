"""The definition budget of the tools ``/mcp`` publishes.

Every published tool costs its description and its JSON Schema in every conversation
the athlete's own Claude holds, before a word is said. The cost is measured per tool as
``len(description_for(fn)) + len(json.dumps(schema_for(fn), ensure_ascii=False))`` —
the description and the schema ``/mcp`` publishes (``traen.app.mcp.toolspec``) — and summed
over ``iter_tools()``. The caps below were set by the MCP pivot's runbook, since
deleted (``b5ff3d60:wiki/overall-project/mcp-pivot/implementation.md`` §2).

``python -m traen.app.mcp.budget`` prints every published tool's two numbers and its
cap, and the total against the target and the hard cap; ``--optional`` adds the
optional tools (``OPTIONAL_TOOLS``), which cost nothing until one is published.

The harness's ``mcp-tool-budget`` check holds the surface to these caps with this
module's metric and constants (``scripts/harness/served_text.py``,
``check_mcp_tool_budget``), so the budget is said once, here.
"""

from __future__ import annotations

import json
import sys
from collections.abc import Callable, Iterable

from traen.app import tools
from traen.app.mcp.toolspec import description_for, schema_for

#: The published surface's total: the most it may cost, and what it aims for.
HARD_CAP_CHARS = 40_000
TARGET_CHARS = 30_000
#: One tool's definition, and the tools allowed more. ``session_stats`` joined the 1,500 tier
#: with the toolkit evaluation's item 5 (2026-10-17): its segment and statistic grammars are
#: published as patterns, about 490 characters on a definition that stood at 998.
PER_TOOL_CAP_CHARS = 1_000
PER_TOOL_CAPS: dict[str, int] = {
    # The toolkit evaluation's item 3 (2026-10-17): the riskiest write's anchor and protocol
    # became enums (14 anchors, 15 protocols) and every parameter gained a description, so the
    # schema checks what it can before the tool runs. 1,966 characters measured; the cap is the
    # round number above it.
    "declare_threshold": 2_000,
    "put_sessions": 2_500,
    "log_activity": 3_300,  # the toolkit evaluation's #4: each strength set's fields, typed (3,299)
    "plan_audit": 1_500,
    "week_review": 1_500,
    "list_interactions": 1_500,
    "athlete_overview": 1_500,
    "session_stats": 1_700,  # 1,500 until its description said when to use it (D315); 1,638 measured
    # The plan store's item write (package 2, published in package 4): the design measured
    # 1,398 characters (P2-FORMATS-SPEC §8.1). Its description in full sentences since D315: 1,580.
    "put_plan_items": 1_600,
    # A check-in asked on planned-session days (2026-11-23, issue 4 of the read-tool survey):
    # `on_session` costs about 195 characters of schema, and without it a long-run question could
    # only be asked daily. 1,174 measured; the cap is the round number above it.
    "create_check_in": 1_200,
    # The hardest part's label (D308): `effort_label` with its four words, `fresh` and
    # `minutes_in_reserve` cost 192 characters of schema on a definition that stood at 990, and the
    # sentence that says what they are about 162. 1,344 measured; 1,471 with the ratings' scales in
    # words (D315).
    "record_session_report": 1_500,
    # An AI agent's whole curve and zones in one call (WORKLOG D318): the eighteen points named, or the
    # first call is refused for guessing them, and which zones they are. 1,577 measured.
    "record_estimate": 1_600,
    # What a candidate state is and why resting HR does not confirm it, said in full (D315): 1,065.
    "wellness": 1_100,
    # The second opinion (roadmap idea 22). Asking has six fields that only their descriptions keep apart: the draft
    # without its reasons, the reasons, and what the athlete said. Reading says what a point's two weights mean and that
    # the decision stays the coach's, and carries the answers' schema. 1,596 and 1,386 measured.
    "ask_second_opinion": 1_600,
    "second_opinion": 1_400,
}


#: How a definition is written: the description one paragraph, in full sentences, of what the tool
#: does, when to use it and what it leaves to another; each parameter description a line of units,
#: defaults and allowed values. The runbook's 400 for a description squeezed several into shorthand,
#: and Anthropic's tool guide calls a detailed description, at least 3 to 4 sentences, by far the most
#: important factor in how a tool is used (WORKLOG D315). Room to say it, not a length to fill.
DESCRIPTION_CAP_CHARS = 700
PARAMETER_CAP_CHARS = 100


def tool_cap(name: str) -> int:
    """The most one tool's definition may cost."""
    return PER_TOOL_CAPS.get(name, PER_TOOL_CAP_CHARS)


def sizes(named: Iterable[tuple[str, Callable]]) -> list[tuple[str, int, int]]:
    """``(name, description_chars, schema_chars)`` for each ``(name, callable)``: the
    description and the schema exactly as ``/mcp`` publishes them."""
    return [
        (name, len(description_for(fn)), len(json.dumps(schema_for(fn), ensure_ascii=False)))
        for name, fn in named
    ]


def definition_sizes() -> list[tuple[str, int, int]]:
    """``(name, description_chars, schema_chars)`` for every published tool, in
    registry order."""
    return sizes(tools.iter_tools())


def optional_definition_sizes() -> list[tuple[str, int, int]]:
    """The same for every optional tool: what publishing it would cost."""
    return sizes(tools.iter_optional_tools())


def parameter_descriptions(schema: dict, path: str = "") -> list[tuple[str, str]]:
    """Every ``(path, description)`` a tool's schema carries below its top level: each
    parameter's, and a nested object's fields' and an array's items', at any depth."""
    found: list[tuple[str, str]] = []
    if path and isinstance(schema.get("description"), str):
        found.append((path, schema["description"]))
    for key, value in schema.items():
        if key == "properties" and isinstance(value, dict):
            for name, sub in value.items():
                if isinstance(sub, dict):
                    found += parameter_descriptions(sub, f"{path}.{name}" if path else name)
        elif key in ("items", "additionalProperties") and isinstance(value, dict):
            found += parameter_descriptions(value, f"{path}[]" if path else key)
        elif key in ("anyOf", "oneOf", "allOf", "prefixItems") and isinstance(value, list):
            for sub in value:
                if isinstance(sub, dict):
                    found += parameter_descriptions(sub, path or key)
        elif key == "$defs" and isinstance(value, dict):
            for name, sub in value.items():
                if isinstance(sub, dict):
                    found += parameter_descriptions(sub, f"$defs.{name}")
    return found


def total_chars(sizes: Iterable[tuple[str, int, int]]) -> int:
    """The sum of every tool's description and schema."""
    return sum(description + schema for _, description, schema in sizes)


def _table(title: str, sizes: list[tuple[str, int, int]]) -> list[str]:
    width = max([len(name) for name, _, _ in sizes] + [len("tool")])
    lines = [title, f"{'tool':<{width}}  {'description':>11}  {'schema':>7}  {'total':>7}  {'cap':>6}"]
    for name, description, schema in sizes:
        size, cap = description + schema, tool_cap(name)
        flag = "  OVER" if size > cap else ""
        lines.append(f"{name:<{width}}  {description:>11,}  {schema:>7,}  {size:>7,}  {cap:>6,}{flag}")
    return lines


def report(*, optional: bool = False) -> str:
    """The budget as ``python -m traen.app.mcp.budget`` prints it."""
    published = definition_sizes()
    total = total_chars(published)
    over = sum(1 for name, d, s in published if d + s > tool_cap(name))
    lines = _table("Published tools (iter_tools):", published)
    lines += [
        "",
        f"published: {len(published)} tools, {total:,} characters "
        f"(target {TARGET_CHARS:,}, hard cap {HARD_CAP_CHARS:,}); {over} over their own cap",
    ]
    if optional:
        extra = optional_definition_sizes()
        lines += ["", *_table("Optional tools (OPTIONAL_TOOLS, unpublished):", extra), "",
                  f"optional: {len(extra)} tools, {total_chars(extra):,} characters"]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    print(report(optional="--optional" in args))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
