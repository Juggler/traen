"""Each test runs in the tenancy mode of the surface it tests (``pytest_runtest_setup``, tests/traen/conftest.py).

A test under a ``FAIL_CLOSED_DIRS`` folder, or marked ``fail_closed``, runs as production's server does:
no implicit athlete. Any other test keeps the CLI's implicit default athlete, whatever the test before
it left (``sync`` flips the process-wide flag).
"""

from __future__ import annotations

from pathlib import Path

import pytest
from typer.testing import CliRunner

from tests.traen.conftest import FAIL_CLOSED_DIRS
from traen.cli import app
from traen.db import context
from traen.db.context import DEFAULT_ATHLETE_ID, MissingAthleteContextError, current_athlete_id
from traen.db.tenancy import provision_user


def test_a_test_elsewhere_keeps_the_default_athlete():
    assert not context._fail_closed()
    assert current_athlete_id() == DEFAULT_ATHLETE_ID


@pytest.mark.fail_closed
def test_a_marked_test_has_no_implicit_athlete():
    assert context._fail_closed()
    with pytest.raises(MissingAthleteContextError):
        current_athlete_id()
    with context.use_athlete(DEFAULT_ATHLETE_ID):
        assert current_athlete_id() == DEFAULT_ATHLETE_ID


@pytest.fixture(scope="module")
def mode_at_module_setup() -> bool:
    """Built by the one test that asks for it, in that test's setup."""
    return context._fail_closed()


@pytest.mark.fail_closed
def test_a_wider_fixture_of_a_marked_test_is_built_fail_closed(mode_at_module_setup):
    assert mode_at_module_setup is True


def test_the_fail_closed_folders_are_folders_of_the_suite():
    here = Path(__file__).parent
    assert all((here / folder).is_dir() for folder in FAIL_CLOSED_DIRS), FAIL_CLOSED_DIRS


def test_traen_tool_runs_the_mcp_handler_in_the_servers_mode():
    """`traen tool` runs /mcp's handler, so it runs fail-closed as /mcp does (``fail-closed-tests``
    leaves it out for that reason), as `sync`, `doctor` and the db replays run in theirs."""
    provision_user("test|tool-mode")
    assert not context._fail_closed()
    result = CliRunner().invoke(app, ["tool", "sync_status"], env={"TRAEN_SUBJECT": "test|tool-mode"})
    assert result.exit_code == 0, result.output
    assert context._fail_closed()
