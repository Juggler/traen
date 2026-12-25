"""The definition budget of the tools ``/mcp`` publishes (``traen.app.mcp.budget``).

The metric is the MCP pivot's (``b5ff3d60:wiki/overall-project/mcp-pivot/implementation.md`` §2):
per published tool, the characters of its description plus those of its JSON Schema
serialised without ASCII escaping — exactly what ``tools/list`` sends — summed over
``iter_tools()``. The optional tools are measured the same way and counted apart.
"""

from __future__ import annotations

import json

from traen.app import tools
from traen.app.mcp import budget
from traen.app.mcp.server import published_tools
from traen.app.mcp.toolspec import description_for, schema_for


def _metric(named) -> list[tuple[str, int, int]]:
    return [(name, len(description_for(fn)), len(json.dumps(schema_for(fn), ensure_ascii=False)))
            for name, fn in named]


def test_the_sizes_are_the_published_tools_in_registry_order_by_the_runbooks_metric():
    sizes = budget.definition_sizes()
    assert sizes == _metric(tools.iter_tools())
    assert [name for name, _, _ in sizes] == [tool.name for tool in published_tools()]
    # What /mcp publishes is what is measured: the same description and schema.
    for (name, description, schema), tool in zip(sizes, published_tools(), strict=True):
        assert description == len(tool.description) and schema == len(json.dumps(tool.inputSchema,
                                                                                ensure_ascii=False)), name
    assert budget.total_chars(sizes) == sum(d + s for _, d, s in sizes)


def test_the_optional_tools_are_measured_apart():
    optional = budget.optional_definition_sizes()
    assert optional == _metric(tools.iter_optional_tools())
    assert not {name for name, _, _ in optional} & {name for name, _, _ in budget.definition_sizes()}


def test_the_caps_are_the_runbooks():
    assert (budget.HARD_CAP_CHARS, budget.TARGET_CHARS, budget.PER_TOOL_CAP_CHARS) == (40_000, 30_000, 1_000)
    assert (budget.tool_cap("put_sessions"), budget.tool_cap("log_activity")) == (2_500, 3_300)
    for name in ("plan_audit", "week_review", "list_interactions", "athlete_overview"):
        assert budget.tool_cap(name) == 1_500, name
    assert budget.tool_cap("sync_status") == 1_000
    # The toolkit evaluation (item 3): declare_threshold's anchor and protocol became enums.
    assert budget.tool_cap("declare_threshold") == 2_000
    # The descriptions in full sentences (D315).
    assert budget.DESCRIPTION_CAP_CHARS == 700
    assert [budget.tool_cap(name) for name in ("session_stats", "put_plan_items", "record_session_report", "wellness")
            ] == [1_700, 1_600, 1_500, 1_100]


def test_the_report_prints_every_tool_its_cap_and_the_total(capsys):
    assert budget.main([]) == 0
    printed = capsys.readouterr().out
    sizes = budget.definition_sizes()
    for name, _, _ in sizes:
        assert f"\n{name} " in printed, name
    total = budget.total_chars(sizes)
    assert f"published: {len(sizes)} tools, {total:,} characters (target 30,000, hard cap 40,000)" in printed
    over = sum(1 for name, d, s in sizes if d + s > budget.tool_cap(name))
    assert f"{over} over their own cap" in printed
    assert "Optional tools" not in printed

    budget.main(["--optional"])
    with_optional = capsys.readouterr().out
    for name, _, _ in budget.optional_definition_sizes():
        assert f"\n{name} " in with_optional, name
    assert f"optional: {len(budget.optional_definition_sizes())} tools" in with_optional
