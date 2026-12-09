"""The plan store's three published definitions fit the budget (P2 §8.1, P4 A.8).

Each definition of ``plan_brief``, ``plan_items`` and ``put_plan_items`` (its description and schema,
measured as ``/mcp`` publishes it) fits its cap in ``traen/app/mcp/budget.py``, each description and
parameter description its own cap, and the published set stays under the hard cap.
"""

from __future__ import annotations

import sys

from tests.traen.app.tool_sets import CORE_TOOLS
from traen.app import tools
from traen.app.mcp import budget

THREE = [(name, fn) for name, fn in tools.iter_tools() if name in ("plan_brief", "plan_items", "put_plan_items")]


def test_the_three_are_published_under_their_own_names():
    assert [name for name, _ in THREE] == ["plan_brief", "plan_items", "put_plan_items"]
    assert all(getattr(tools, name) is fn for name, fn in THREE)
    assert len(budget.definition_sizes()) == len(CORE_TOOLS)


def test_each_definition_fits_its_caps_and_the_set_stays_under_the_hard_cap():
    sizes = budget.sizes(THREE)
    for name, description, schema in sizes:
        print(f"{name}: description {description}, schema {schema}, total {description + schema} "
              f"of {budget.tool_cap(name)}", file=sys.stderr)
        assert description + schema <= budget.tool_cap(name), name
        assert description <= budget.DESCRIPTION_CAP_CHARS, name
    for name, fn in THREE:
        from traen.app.mcp.toolspec import schema_for

        for where, text in budget.parameter_descriptions(schema_for(fn)):
            assert len(text) <= budget.PARAMETER_CAP_CHARS, (name, where, len(text))
    total = budget.total_chars(budget.definition_sizes())
    print(f"published: {total} of {budget.HARD_CAP_CHARS} (target {budget.TARGET_CHARS})",
          file=sys.stderr)
    assert total <= budget.HARD_CAP_CHARS


def test_the_item_write_has_its_own_cap():
    assert budget.tool_cap("put_plan_items") == 1_500
