"""The `traen commitments` CLI — gap 22's athlete-facing surface.

This file exists because of a defect it would have caught. Splitting the store
into `commitment_read` / `commitments` left the CLI's `list` verb importing a
function that had moved, and NOTHING failed: every store test called the store
directly, so the caller was never exercised. It surfaced only when the command
was actually run.

**A boundary is not covered until something exercises the CALLER** — gap 9
recorded exactly this after its record card handed a save queue a body the queue
could not take while the REST suite stayed green. The rendering assertions here
are strings, not just types, for gap 2's reason.
"""

from __future__ import annotations

import json

import pytest
from typer.testing import CliRunner

from traen.cli import app

runner = CliRunner()
pytestmark = pytest.mark.usefixtures("cli_subject")  # the command acts on the athlete TRAEN_SUBJECT names

_DECLARATION = """
label: Bike commute
sport: bike
active_from: 2026-08-10
recurrence: {days: [mon, tue, wed, thu, fri], times_per_day: 2}
expected: {duration_minutes: 30, distance_km: 13, intensity_zone: 1, estimated_load: 17}
load_basis: device
consumes_availability: false
match_rule: {duration_minutes_min: 20, duration_minutes_max: 45}
"""


@pytest.fixture()
def declared(tmp_path):
    """One declared commitment, added through the CLI itself."""
    path = tmp_path / "commute.yaml"
    path.write_text(_DECLARATION, encoding="utf-8")
    result = runner.invoke(app, ["commitments", "add", "--file", str(path)])
    assert result.exit_code == 0, result.output
    (cid,) = {w.strip(":") for w in result.output.split() if w.startswith("c_")}
    return cid


def _ids(output: str) -> list[str]:
    return [w.strip(":") for w in output.split() if w.startswith("c_")]


def test_add_then_list_round_trips_through_the_cli(declared):
    result = runner.invoke(app, ["commitments", "list"])
    assert result.exit_code == 0, result.output
    assert declared in result.output


def test_list_renders_the_briefing_line_and_the_authority(declared):
    out = runner.invoke(app, ["commitments", "list"]).output
    assert "Bike commute" in out and "mon-fri" in out and "x 2/day" in out
    assert "26 km/day" in out and "~60 min/day" in out and "~34 TSS/day" in out
    assert "outside the training-time budget" in out
    assert "may not author or modify" in out


def test_nothing_the_cli_prints_reads_as_a_completion_verdict(declared):
    """An occurrence is never missed, completed, partial or modified — and gap 2's
    lesson is that a correct model can still have a CLI that says otherwise."""
    out = runner.invoke(app, ["commitments", "list"]).output.lower()
    assert not any(w in out for w in ("missed", "completed", "compliance", "adherence"))


def test_list_json_is_machine_readable(declared):
    result = runner.invoke(app, ["commitments", "list", "--json"])
    payload = json.loads(result.output)
    assert payload["commitments"][0]["label"] == "Bike commute"
    assert payload["commitments"][0]["consumes_availability"] is False


def test_an_empty_store_says_so_rather_than_printing_a_header():
    out = runner.invoke(app, ["commitments", "list"]).output
    assert "No standing commitments declared." in out


def test_skip_then_clear_both_work_from_the_cli(declared):
    added = runner.invoke(app, [
        "commitments", "skip", declared,
        "--start", "2026-08-17", "--end", "2026-08-28", "--reason", "summer holiday",
    ])
    assert added.exit_code == 0, added.output
    assert "skip 2026-08-17..2026-08-28 — summer holiday" in added.output

    cleared = runner.invoke(app, [
        "commitments", "skip", declared,
        "--start", "2026-08-17", "--end", "2026-08-28", "--reason", "summer holiday", "--clear",
    ])
    assert cleared.exit_code == 0, cleared.output
    assert "skip 2026-08-17" not in cleared.output


def test_a_single_day_skip_renders_as_one_date(declared):
    out = runner.invoke(app, [
        "commitments", "skip", declared, "--start", "2026-08-17", "--reason", "WFH",
    ]).output
    assert "skip 2026-08-17 — WFH" in out


def test_skip_without_a_reason_is_refused(declared):
    result = runner.invoke(app, ["commitments", "skip", declared, "--start", "2026-08-17"])
    assert result.exit_code == 2
    assert "reason is required" in result.output


def test_end_retires_it_and_the_row_survives(declared):
    ended = runner.invoke(app, ["commitments", "end", declared, "--on", "2026-08-12"])
    assert ended.exit_code == 0, ended.output
    assert "[ended 2026-08-12]" in ended.output
    # Still listed by default — an ended commitment explains a past window.
    assert declared in runner.invoke(app, ["commitments", "list"]).output
    # And filtered out by --active-only.
    assert declared not in runner.invoke(app, ["commitments", "list", "--active-only"]).output


def test_ending_before_it_started_exits_nonzero_with_the_reason(declared):
    result = runner.invoke(app, ["commitments", "end", declared, "--on", "2020-01-01"])
    assert result.exit_code == 2
    assert "never stood" in result.output


def test_an_invalid_declaration_exits_nonzero_rather_than_writing(tmp_path):
    bad = tmp_path / "bad.yaml"
    # `device` basis with no match_rule: it would attribute nothing while looking
    # configured, which is the whole reason the model refuses it.
    bad.write_text(
        "label: X\nsport: bike\nactive_from: 2026-08-10\n"
        "recurrence: {days: [mon]}\nexpected: {duration_minutes: 30}\n"
        "load_basis: device\nconsumes_availability: false\n",
        encoding="utf-8",
    )
    result = runner.invoke(app, ["commitments", "add", "--file", str(bad)])
    assert result.exit_code == 2
    assert "match_rule" in result.output
    assert "No standing commitments declared." in runner.invoke(app, ["commitments", "list"]).output
