import pytest
from typer.testing import CliRunner

from traen.cli import app

runner = CliRunner()


def test_help_lists_program_description():
    result = runner.invoke(app, ["--help"])
    assert result.exit_code == 0
    assert "training data toolbelt" in result.output


def test_unlisted_dashboard_and_interactions_commands_are_gone():
    """`traen dashboard export` and `traen interactions list` were listed nowhere and called by
    nothing (WP27): the app serves the snapshot and the `list_interactions` tool reads the
    interactions. The CLI still starts, and neither group is registered any more."""
    groups = {group.name for group in app.registered_groups}
    assert "dashboard" not in groups
    assert "interactions" not in groups
    assert runner.invoke(app, ["--help"]).exit_code == 0
    assert runner.invoke(app, ["dashboard", "export"]).exit_code != 0
    assert runner.invoke(app, ["interactions", "list"]).exit_code != 0


def test_the_root_help_renders_on_a_cp1252_console():
    """``traen --help`` is the one help that renders before ``main`` reconfigures the output to UTF-8
    (``configure_output_encoding``; any other command's help comes after it), so on the owner's
    Windows console it is written in cp1252: the root text and every command's first line must encode
    there. Under ASCII it does not render, which is how this test fails."""
    result = CliRunner(charset="cp1252").invoke(app, ["--help"])
    assert result.exit_code == 0 and result.exception is None, result.exception
    assert "training data toolbelt" in result.output


@pytest.mark.parametrize("argv", [
    ["corrections", "apply", "garmin:1", "--from", "0", "--to", "60", "--method", "no_reading", "--finding", "nope"],
    ["users", "add", "github|someone", "--athlete", "not-a-uuid"],
    ["commitments", "end", "c_0000000000", "--on", "2026-13-01"],
    ["commitments", "skip", "c_0000000000", "--start", "tomorrow", "--reason", "x"],
    ["commitments", "skip", "c_0000000000", "--start", "2026-10-01", "--end", "20261002", "--reason", "x"],
    ["db", "retransform", "--since", "2026/10/01", "--athlete", "github|someone"],
], ids=["corrections-finding", "users-athlete", "commitments-on", "commitments-start", "commitments-end", "db-since"])
def test_a_malformed_date_or_uuid_is_refused_with_exit_2_and_no_traceback(argv):
    """I-13: these once reached `date.fromisoformat` / `uuid.UUID` unguarded and printed a traceback (exit 1);
    the typed options refuse them as every other command refuses bad input, before anything runs."""
    result = runner.invoke(app, argv)
    assert result.exit_code == 2, result.output
    assert result.exception is None or isinstance(result.exception, SystemExit)
    assert "Traceback" not in result.output and "Invalid value" in result.output
