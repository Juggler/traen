"""``chat-reads-through-tools`` catches the coach chat's own code, or the second opinion's, reaching the plan store or
a stored page.

The chat sends what its tools return to a model; its own modules (prompt, clock line, search, compaction) must
not read the plan store or the pages around the published tools. One failing plant, and the near-miss the
check must let through: a published tool's name that equals a table's (the chat's labels name ``plan_items``).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from scripts.harness import architecture


def _plant(root: Path, relative: str, source: str) -> None:
    (root / relative).write_text(source, encoding="utf-8")


@pytest.mark.parametrize("package", ["traen/chat", "traen/opinion"])
def test_a_module_that_reads_the_plan_store_fails(scratch_tree, package):
    _plant(scratch_tree, f"{package}/_probe.py", "from traen.plan.items_read import StoredItems\n")
    result = architecture.check_chat_reads_through_tools()
    assert not result.ok and f"{package}/_probe.py imports traen.plan.items_read" in result.detail, result.detail


def test_a_label_naming_a_tool_that_shares_a_tables_name_passes(scratch_tree):
    _plant(scratch_tree, "traen/chat/_probe.py", 'LABELS = {"plan_items": "Reading the plan"}\n')
    result = architecture.check_chat_reads_through_tools()
    assert result.ok, result.detail
