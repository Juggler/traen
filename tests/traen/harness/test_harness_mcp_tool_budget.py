"""The ``mcp-tool-budget`` guard: the definitions ``/mcp`` publishes fit their budget.

The metric and the caps are ``traen.app.mcp.budget``'s (the MCP pivot's runbook, §2): a hard
cap of 40,000 characters for the published set, a cap per tool, one paragraph of at most 700
characters per description and 100 per parameter description. The guard is green on the
registry and red on planted definitions over each cap, published or optional.
"""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

from pydantic import Field

from scripts.harness import served_text
from traen.app import tools
from traen.app.mcp import budget
from traen.app.mcp.toolspec import schema_for

ROOT = Path(__file__).resolve().parents[3]


def _tool(name: str, description_chars: int, parameter: str | None = None) -> tuple[str, object]:
    """A planted tool: a description of the given length and, optionally, one described
    parameter. Its annotations are set as objects (this module's would be strings)."""
    def planted(window=7):
        return {}

    planted.__name__ = name
    planted.__doc__ = "x" * description_chars
    annotation = int if parameter is None else Annotated[int, Field(description=parameter)]
    planted.__annotations__ = {"window": annotation, "return": dict}
    return name, planted


def test_the_registry_is_within_its_budget_and_the_report_carries_the_total():
    result = served_text.check_mcp_tool_budget()
    assert result.ok, result.detail
    sizes = budget.definition_sizes()
    total = budget.total_chars(sizes)
    # The guard's metric is the budget module's, to the character.
    assert f"{len(sizes)} published tools, {total:,} characters (target 30,000, hard cap 40,000)" in result.report
    for name, description, schema in sizes:
        assert f"| `{name}` | {description:,} | {schema:,} | {description + schema:,} |" in result.report, name
    # Package 4: the core 32. The design took them over the 30,000 target (30,311 measured on its
    # stand-ins, FINAL-DESIGN-v2 §4), so the pin is a ceiling just above what was published, far
    # under the hard cap: a growth past it is a decision, not a drift. 31,255 after fix round 1; the
    # swim change's 18 fit in the room left (WORKLOG D150). 31,658 with the check-ins' on_session
    # (D165, +348: without it a long-run question could only be asked daily). The core 33 with
    # query_training_data (D206, +806) measured 29,853; the core 32 without zone_distribution
    # (D226, -667) measure 29,186, and 29,208 with the load tools' descriptions without ratios (D227, +22).
    # Full sentences took them to 31,628 (D315); the core 33 with record_estimate (D318, +1,577, and 239 to
    # say what an AI estimate is where two reads serve it) measure 33,444. The facts of a session's key part and
    # which key sessions nobody has assessed, said in the three reads that serve them, take it to 33,642. The core 35
    # with the second opinion's two (roadmap idea 22, +2,982: six fields only their descriptions keep apart, and
    # what a point is and is not) measure 36,624. The answer a check-in's coach wants looked at before the weekly
    # review (roadmap idea 24, +240: look_when on the two verbs that write one) takes them to 36,864. The athlete's own
    # week, named in the two reads that hold it (the brief, the audit: +81), takes them to 36,945; their limits,
    # preferences and equipment, in the brief and as a kind, fit in the room left.
    assert len(sizes) == 35 and total <= 36_950 <= budget.HARD_CAP_CHARS


def test_a_published_set_over_the_hard_cap_fails_though_every_tool_fits():
    # 90 tools of a 400-character description and a small schema: each within every cap.
    published = [_tool(f"planted_{i}", 400, "Days back.") for i in range(90)]
    sizes = budget.sizes(published)
    assert all(d + s <= 1_000 for _, d, s in sizes) and budget.total_chars(sizes) > 40_000
    result = served_text.check_mcp_tool_budget(published=published, optional=[])
    assert not result.ok
    assert f"the 90 published tools cost {budget.total_chars(sizes):,} characters, over the hard cap" in result.detail
    assert "over its cap" not in result.detail and "over 700" not in result.detail


def _wide_tool(name: str) -> tuple[str, object]:
    """A tool whose eight described parameters put it over 1,000 characters, though its
    description and each parameter's are within their own caps."""
    def wide(p0=0, p1=0, p2=0, p3=0, p4=0, p5=0, p6=0, p7=0):
        return {}

    wide.__name__ = name
    wide.__doc__ = "x" * 300
    wide.__annotations__ = {f"p{i}": Annotated[int, Field(description="z" * 90)] for i in range(8)} | {"return": dict}
    return name, wide


def test_a_tool_over_its_own_cap_fails_published_or_optional():
    wide = _wide_tool("wide_tool")
    ((_, description, schema),) = budget.sizes([wide])
    assert 1_000 < description + schema <= 2_500
    for published, optional, tier in (([wide], [], "published"), ([], [wide], "optional")):
        result = served_text.check_mcp_tool_budget(published=published, optional=optional)
        assert not result.ok, tier
        assert f"{tier} tool wide_tool costs {description + schema:,} characters" in result.detail, tier
        assert "over its cap of 1,000" in result.detail
    # A tool with a wider cap is held to that cap, not to 1,000.
    assert served_text.check_mcp_tool_budget(published=[("put_sessions", wide[1])], optional=[]).ok


def test_a_long_description_or_parameter_description_fails():
    result = served_text.check_mcp_tool_budget(published=[_tool("wordy_tool", 701)], optional=[])
    assert not result.ok and "wordy_tool's description is 701 characters, over 700" in result.detail
    result = served_text.check_mcp_tool_budget(published=[], optional=[_tool("wordy_tool", 200, "p" * 101)])
    assert not result.ok
    assert "wordy_tool's parameter window has a 101-character description, over 100" in result.detail
    assert served_text.check_mcp_tool_budget(published=[_tool("tidy_tool", 700, "p" * 100)], optional=[]).ok


def test_nested_parameter_descriptions_are_read_at_any_depth():
    schema = {
        "type": "object",
        "properties": {
            "items": {"type": "array", "description": "top", "items": {
                "type": "object", "properties": {"day": {"type": "string", "description": "nested"}},
            }},
            "value": {"anyOf": [{"type": "number"}, {"type": "string"}], "description": "either"},
        },
    }
    assert budget.parameter_descriptions(schema) == [("items", "top"), ("items[].day", "nested"),
                                                     ("value", "either")]
    # The registry's own published schemas are read the same way, and every one fits.
    for name, fn in tools.iter_tools():
        for path, text in budget.parameter_descriptions(schema_for(fn)):
            assert len(text) <= budget.PARAMETER_CAP_CHARS, (name, path)
