"""The ``detached-model-calls`` guard knows both model jobs: the swim parse and the shoe pick (WP45, PR 3).

Green on the served tree; red on a scratch copy whose ``server.py`` no longer starts or stops the shoe-pick
sweep, and on one whose request handler, or tool, awaits a model call inline.
"""

from __future__ import annotations

import pytest

from scripts.harness import architecture, gate


def test_the_served_tree_passes():
    result = architecture.check_detached_model_calls()
    assert result.ok, result.detail


def test_the_guard_is_in_the_harness():
    assert gate.CHECKS["detached-model-calls"].run is architecture.check_detached_model_calls


def test_the_shoe_pick_is_a_detached_model_call():
    assert "name_rule_row(" in architecture.DETACHED_MODEL_CALLS
    assert {"SHOE_PICKS.start_sweeper()", "SHOE_PICKS.shutdown()"} <= set(architecture.JOB_LIFECYCLE)
    assert {"JOBS.adopt_orphans()", "JOBS.start_sweeper()", "JOBS.shutdown()"} <= set(architecture.JOB_LIFECYCLE)


@pytest.mark.parametrize("call", ["SHOE_PICKS.start_sweeper()", "SHOE_PICKS.shutdown()"])
def test_a_server_that_drops_the_shoe_sweep_fails(scratch_tree, call):
    server = scratch_tree / "traen" / "app" / "server.py"
    server.write_text(server.read_text(encoding="utf-8").replace(call, "None"), encoding="utf-8")
    result = architecture.check_detached_model_calls()
    assert not result.ok
    assert f"no longer runs `{call}`" in result.detail


@pytest.mark.parametrize("rel", ["traen/app/tools/planted_shoe_check.py", "traen/app/mcp/planted_host.py"])
def test_a_tool_that_calls_the_model_inline_fails(scratch_tree, rel):
    """An MCP tool call is a request too; the scan read only the top-level `traen/app/*.py`, so a tool
    under `traen/app/tools/` (or the host under `traen/app/mcp/`) calling the model inline passed
    (round 2's survey, K-8)."""
    (scratch_tree / rel).write_text("def check(text):\n    return tracked_message(text)\n", encoding="utf-8")
    result = architecture.check_detached_model_calls()
    assert not result.ok
    assert f"{rel}:2 calls tracked_message inline" in result.detail


def test_a_handler_that_awaits_the_shoe_call_fails(scratch_tree):
    planted = scratch_tree / "traen" / "app" / "planted_shoe_route.py"
    planted.write_text("async def route(run):\n    return await name_rule_row(run, subject='x')\n", encoding="utf-8")
    result = architecture.check_detached_model_calls()
    assert not result.ok
    assert "planted_shoe_route.py:2 calls name_rule_row inline" in result.detail


def test_a_tool_docstring_that_names_the_call_passes(scratch_tree):
    """A tool's docstring is published prose: saying the call runs in the background is no call."""
    planted = scratch_tree / "traen" / "app" / "tools" / "planted_prose.py"
    planted.write_text(
        'def check(text):\n    """Starts the pick.\n\n    `tracked_message(...)` runs in the background.\n    """\n'
        "    return None\n",
        encoding="utf-8",
    )
    result = architecture.check_detached_model_calls()
    assert result.ok, result.detail
