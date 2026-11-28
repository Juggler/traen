"""A command that acts on one athlete refuses, clearly, when the CLI is not told which (WP39, L3).

Without ``TRAEN_SUBJECT`` (or ``--athlete``, where a command takes it) the CLI used to act on its
default tenant, a placeholder no user belongs to: on a database without that row a write died in a
foreign-key traceback and a dry run reported against an empty tenant; where the row exists
(production's old one) a write landed there silently. The refusals run on the suite's database,
which holds the default athlete, so a write that slipped through would have a row to land on: the
check reads only the environment and refuses before any query. The named-athlete run starts from
what ``traen coach upgrade`` bootstraps, which seeds no athlete.
"""

from __future__ import annotations

import json

import pytest
from typer.testing import CliRunner

from traen.cli import app
from traen.db.context import SUBJECT_ENV

runner = CliRunner()

SUBJECT = "test|cli-subject"

_COMMITMENT = (
    "label: Bike commute\nsport: bike\nactive_from: 2026-08-10\n"
    "recurrence: {days: [mon, tue, wed, thu, fri], times_per_day: 2}\n"
    "expected: {duration_minutes: 30, distance_km: 13, intensity_zone: 1, estimated_load: 17}\n"
    "load_basis: device\nconsumes_availability: false\n"
    "match_rule: {duration_minutes_min: 20, duration_minutes_max: 45}\n"
)
_IMPORT_ROW = json.dumps({
    "sport": "run", "title": "Run 40 min", "date": "2018-07-02", "duration_minutes": 40,
    "distance_km": 8.0, "source": "import",
})

#: Every command that acts on the ambient athlete, with valid arguments: each would reach the database.
_COMMANDS = {
    "flag": ["flag", "9100000001", "--reason", "no GPS"],
    "unflag": ["unflag", "9100000001"],
    "flags": ["flags"],
    "commitments list": ["commitments", "list"],
    "commitments add": ["commitments", "add", "--file", "{commitment}"],
    "commitments end": ["commitments", "end", "c_1", "--on", "2026-09-01"],
    "commitments skip": ["commitments", "skip", "c_1", "--start", "2026-09-01", "--reason", "holiday"],
    "thresholds declare": ["thresholds", "declare", "--sport", "bike", "--anchor", "ftp", "--value", "250"],
    "import-activities": ["import-activities", "{rows}"],
    "import-activities --apply": ["import-activities", "{rows}", "--apply"],
    "athlete timezone": ["athlete", "timezone"],
    "athlete set-timezone": ["athlete", "set-timezone", "Europe/Copenhagen"],
    "athlete sex": ["athlete", "sex"],
    "athlete set-sex": ["athlete", "set-sex", "female"],
}


@pytest.fixture
def files(tmp_path) -> dict[str, str]:
    commitment = tmp_path / "commute.yaml"
    commitment.write_text(_COMMITMENT, encoding="utf-8")
    rows = tmp_path / "sessions.jsonl"
    rows.write_text(_IMPORT_ROW + "\n", encoding="utf-8")
    return {"commitment": str(commitment), "rows": str(rows)}


def _argv(name: str, files: dict[str, str]) -> list[str]:
    return [part.format(**files) for part in _COMMANDS[name]]


def _bootstrap() -> None:
    upgraded = runner.invoke(app, ["coach", "upgrade"], env={SUBJECT_ENV: ""})
    assert upgraded.exit_code == 0, upgraded.output


@pytest.mark.parametrize("name", list(_COMMANDS))
def test_a_writing_command_without_traen_subject_refuses_clearly(files, name):
    result = runner.invoke(app, _argv(name, files), env={SUBJECT_ENV: ""})
    assert result.exit_code == 2, result.output
    assert f"set {SUBJECT_ENV} to a provisioned user" in result.stderr, result.output
    assert result.exception is None or isinstance(result.exception, SystemExit)


def test_the_same_commands_still_run_for_a_named_athlete(fresh_database, files):
    """With the subject set, or ``--athlete`` given, the command runs as before."""
    _bootstrap()
    added = runner.invoke(app, ["users", "add", SUBJECT], env={SUBJECT_ENV: ""})
    assert added.exit_code == 0, added.output

    listed = runner.invoke(app, ["flags"], env={SUBJECT_ENV: SUBJECT})
    assert listed.exit_code == 0, listed.output
    assert listed.stdout.strip() == "no flagged recordings"

    dry = runner.invoke(app, ["import-activities", files["rows"], "--athlete", SUBJECT, "--json"],
                        env={SUBJECT_ENV: ""})
    assert dry.exit_code == 0, dry.output
    assert json.loads(dry.stdout)["written"] == 1
