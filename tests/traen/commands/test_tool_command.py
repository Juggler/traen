"""`traen tool` runs a read tool through the path /mcp uses and prints exactly what it returns (WP29 4a)."""

from __future__ import annotations

import json

import anyio
import pytest
from typer.testing import CliRunner

from traen.app import tools
from traen.app.mcp.toolspec import spec_for
from traen.cli import app
from traen.commands import tool as tool_command
from traen.db.tenancy import provision_user

runner = CliRunner()
SUBJECT = "test|tool-command"


def _reads() -> list[tuple[str, object, bool]]:
    return [*((n, f, True) for n, f in tools.iter_tools() if tools.is_read_only(f)),
            *((n, f, False) for n, f in tools.iter_optional_tools() if tools.is_read_only(f))]


def _writes() -> list[str]:
    return [n for n, f in [*tools.iter_tools(), *tools.iter_optional_tools()] if not tools.is_read_only(f)]


def test_the_caller_is_never_the_athletes_own_claude():
    assert tool_command.CLI_CALLER == "cli"


def test_list_names_every_read_tool_and_marks_the_unpublished_and_no_write():
    listed = runner.invoke(app, ["tool", "--list"])
    assert listed.exit_code == 0, listed.output
    lines = listed.stdout.splitlines()
    assert [line.split()[0] for line in lines] == [name for name, _, _ in _reads()]
    for line, (name, _, published) in zip(lines, _reads()):
        assert ("(unpublished)" in line) is (not published), line
    assert not set(_writes()) & {line.split()[0] for line in lines}
    assert len(lines) == 29 and sum("(unpublished)" in line for line in lines) == 6


@pytest.mark.parametrize("name", [
    "sync_now", "declare_threshold", "put_sessions", "put_plan_items", "plan_revert", "log_activity",
    "record_session_report",
    "create_check_in", "update_check_in", "answer_check_in", "delete_logged_activity", "set_athlete_timezone",
])
def test_a_write_is_refused_before_anything_runs(monkeypatch, name):
    provision_user(SUBJECT)
    assert name in _writes()

    def nothing_runs(*args, **kwargs):
        raise AssertionError("a refused write built a spec")

    monkeypatch.setattr("traen.app.mcp.toolspec.spec_for", nothing_runs)
    result = runner.invoke(app, ["tool", name, "x=1"], env={"TRAEN_SUBJECT": SUBJECT})
    assert result.exit_code == 2
    where = "the athlete's Claude, through the traen plugin (/mcp)"
    if name == "declare_threshold":
        where += "; from the CLI, `traen thresholds declare`"
    elif name == "set_athlete_timezone":
        where += "; from the CLI, `traen athlete set-timezone`"
    assert result.stderr.strip() == (
        f"error: {name} writes, and traen tool runs read tools only. That write is made by {where}."
    )


def test_an_unknown_tool_and_a_missing_athlete_are_refused():
    provision_user(SUBJECT)
    unknown = runner.invoke(app, ["tool", "week"], env={"TRAEN_SUBJECT": SUBJECT})
    assert unknown.exit_code == 2 and "no tool 'week'" in unknown.stderr
    nobody = runner.invoke(app, ["tool", "sync_status"], env={"TRAEN_SUBJECT": ""})
    assert nobody.exit_code == 2 and "set TRAEN_SUBJECT" in nobody.stderr


def _through_mcp(name: str, args: dict) -> tuple[bool, str]:
    fn = dict([*tools.iter_tools(), *tools.iter_optional_tools()])[name]
    result = anyio.run(spec_for(name, fn, SUBJECT, caller="mcp").handler, args)
    return result.is_error, result.output


@pytest.mark.parametrize("name, cli_args, args", [
    ("sync_status", [], {}),
    ("read_authoring_contract", [], {}),
    ("plan_week", ["full=true"], {"full": True}),
    ("week_review", ["iso_week=last", "detail=true"], {"iso_week": "last", "detail": True}),
    ("training_load", ["days=120", "granularity=week"], {"days": 120, "granularity": "week"}),
    ("athlete_overview", ['sections:=["all"]'], {"sections": ["all"]}),
    ("benchmarks", ["sport=bike"], {"sport": "bike"}),
    ("activity_detail", ["activity_key=nope"], {"activity_key": "nope"}),
])
def test_a_read_prints_byte_for_byte_what_mcp_returns(name, cli_args, args):
    provision_user(SUBJECT)
    is_error, before = _through_mcp(name, args)
    result = runner.invoke(app, ["tool", name, *cli_args], env={"TRAEN_SUBJECT": SUBJECT})
    # A read that prints the time of day (athlete_overview) may cross a minute between the
    # two calls; the CLI's output must equal the MCP read taken just before or just after it.
    _, after = _through_mcp(name, args)
    expected = {before + "\n", after + "\n"}
    if is_error:
        assert result.exit_code == 1 and result.stderr in expected
    else:
        assert result.exit_code == 0 and result.stdout in expected


def test_an_invalid_argument_is_the_tools_own_refusal():
    provision_user(SUBJECT)
    result = runner.invoke(app, ["tool", "training_load", "days=many"], env={"TRAEN_SUBJECT": SUBJECT})
    assert result.exit_code == 1 and result.stderr.startswith("ERROR: invalid arguments for training_load")


def test_no_read_asks_who_is_writing(monkeypatch):
    """The caller label is stored only by a write (``write_author`` / ``write_channel``): every read
    runs with those made to fail, and none trips them."""
    provision_user(SUBJECT)

    def no_author(*args, **kwargs):
        raise AssertionError("a read asked for its author")

    for module in ("traen.app.surface", "traen.app.tools.activities", "traen.app.tools.interactions",
                   "traen.app.tools.plan"):
        for attr in ("write_author", "write_channel"):
            monkeypatch.setattr(f"{module}.{attr}", no_author, raising=False)
    for name, _, _ in _reads():
        result = runner.invoke(app, ["tool", name], env={"TRAEN_SUBJECT": SUBJECT})
        assert "a read asked for its author" not in (result.stdout + result.stderr), name
        assert result.exit_code in (0, 1), (name, result.stderr)
        if result.exit_code == 0:
            json.loads(result.stdout)
