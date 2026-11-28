"""`traen users` provisioning CLI (step 3)."""

from __future__ import annotations

import json
import re
import uuid

import pytest
from sqlalchemy import delete, select
from typer.testing import CliRunner

from tests.traen.plan_seed import seed_macro, seed_week
from traen.app.surface import use_tool_caller
from traen.cli import app
from traen.db.coach import RlsBypassError
from traen.db.coach_models import CoachMeta
from traen.db.context import use_athlete
from traen.db.identity import User
from traen.db.session import open_session
from traen.db.tenancy import provision_user, resolve_athlete_id, use_subject

# Scenery for one provisioning write, and the hardcoded race date is safe here
# for one reason only: this macro is stored (`seed_macro`) and nothing else. The
# whole-plan checks are framed by the plan; the clock-dated judgment
# (RACE_NO_RESULT, `athlete_today()` since #234) lives in `plan_audit`, which this
# module never calls. Route this fixture through an audit and it must be pinned
# with a clock — `check_dated_fixture_clocks` in the harness says so.
MACRO_YAML = """\
goal_races:
  - name: "Test Race"
    date: 2026-10-01
    priority: A
    sport: triathlon
blocks:
  - name: "Build"
    start_date: 2026-07-13
    end_date: 2026-09-27
    focus: threshold_build
weekly_availability: {tue: 1.5, sun: 2.0}
"""
#: An empty week inside the macro's block: a first plan write with nothing to judge.
WEEK_YAML = 'iso_week: "2026-W29"\nsessions: []\n'


@pytest.fixture(autouse=True)
def _names_its_surface():
    """A tool call names its calling surface; the plan writes below name one."""
    with use_tool_caller("chat"):
        yield


def test_users_add_provisions_and_lists():
    runner = CliRunner()

    added = runner.invoke(app, ["users", "add", "github|alice", "--name", "Alice", "--json"])
    assert added.exit_code == 0, added.output
    payload = json.loads(added.output)
    athlete_id = payload["athlete_id"]
    assert resolve_athlete_id("github|alice") == uuid.UUID(athlete_id)
    # Provisioning writes nothing to the plan store: the fresh athlete's change_seq is 0.
    assert set(payload) == {"subject", "athlete_id"}
    with use_athlete(uuid.UUID(athlete_id)), open_session() as session:
        assert session.execute(select(CoachMeta)).scalar_one().change_seq == 0

    listed = runner.invoke(app, ["users", "list", "--json"])
    assert listed.exit_code == 0, listed.output
    entries = json.loads(listed.output)
    assert len(entries) == 1
    entry = entries[0]
    assert entry["subject"] == "github|alice" and entry["email"] is None
    assert entry["athlete_id"] == athlete_id
    assert entry["last_seen_at"] is not None  # provisioning counts as first sight
    assert entry["routines_paused_at"] is None


def test_users_pause_and_resume_roundtrip():
    runner = CliRunner()
    runner.invoke(app, ["users", "add", "github|carol", "--json"])

    paused = runner.invoke(app, ["users", "pause", "github|carol", "--json"])
    assert paused.exit_code == 0, paused.output
    first = json.loads(paused.output)["routines_paused_at"]
    assert first is not None

    # Re-pausing keeps the original "paused since" date.
    again = runner.invoke(app, ["users", "pause", "github|carol", "--json"])
    assert json.loads(again.output)["routines_paused_at"] == first

    resumed = runner.invoke(app, ["users", "resume", "github|carol", "--json"])
    assert resumed.exit_code == 0, resumed.output
    assert json.loads(resumed.output)["routines_paused_at"] is None

    unknown = runner.invoke(app, ["users", "pause", "nobody@example.com"])
    assert unknown.exit_code == 1


def test_users_add_is_idempotent_on_subject():
    runner = CliRunner()
    first = runner.invoke(app, ["users", "add", "github|bob", "--json"])
    second = runner.invoke(app, ["users", "add", "github|bob", "--json"])
    assert first.exit_code == 0 and second.exit_code == 0
    assert json.loads(first.output)["athlete_id"] == json.loads(second.output)["athlete_id"]


def test_a_re_add_that_would_change_the_user_refuses_and_names_it():
    """`users add` never silently ignores an argument (WP39, F29): a re-add whose --email, --name or
    --athlete differs from what is stored is refused, naming the user; one that repeats them runs."""
    runner = CliRunner()
    added = runner.invoke(app, ["users", "add", "github|dora", "--name", "Dora", "--json"])
    assert added.exit_code == 0, added.output
    athlete_id = json.loads(added.output)["athlete_id"]

    for extra in (["--email", "dora@example.com"], ["--name", "Dorothea"], ["--athlete", str(uuid.uuid4())]):
        again = runner.invoke(app, ["users", "add", "github|dora", *extra])
        assert again.exit_code == 1, again.output
        assert f"github|dora is already provisioned (athlete {athlete_id})" in again.stderr, again.output

    (entry,) = json.loads(runner.invoke(app, ["users", "list", "--json"]).output)
    assert entry["email"] is None and entry["athlete_id"] == athlete_id

    same = runner.invoke(app, ["users", "add", "github|dora", "--name", "Dora", "--athlete", athlete_id, "--json"])
    assert same.exit_code == 0, same.output
    assert json.loads(same.output)["athlete_id"] == athlete_id


def test_users_add_repairs_missing_meta_and_first_plan_writes_succeed():
    athlete_id = provision_user("github|repair")
    with use_athlete(athlete_id), open_session() as session:
        session.execute(delete(CoachMeta))

    repaired_id = provision_user("github|repair")
    assert repaired_id == athlete_id
    with use_athlete(athlete_id), open_session() as session:
        assert session.execute(select(CoachMeta)).scalar_one().change_seq == 0

    with use_subject("github|repair"):
        week = seed_week(WEEK_YAML, base_revision="new", reason="first week write")
        macro = seed_macro(MACRO_YAML, reason="first macro write")

    assert week["entity_ids"] == ["2026-W29"] and week["changed"] is True
    assert macro["entity_ids"] == ["singleton"] and macro["changed"] is True


def test_provision_user_refuses_a_role_that_bypasses_rls(monkeypatch):
    monkeypatch.setattr(
        "traen.db.coach._runtime_role_posture",
        lambda _session: ("owner", False, True),
    )

    with pytest.raises(RlsBypassError, match="bypassrls=True"):
        provision_user("github|unsafe")
    with open_session() as session:  # refused before any row: no user, no athlete
        assert session.execute(select(User).where(User.subject == "github|unsafe")).scalar_one_or_none() is None


def test_serve_help_lists_options():
    result = CliRunner().invoke(app, ["serve", "--help"])
    assert result.exit_code == 0
    out = re.sub(r"\x1b\[[0-9;]*m", "", result.output)  # strip Rich ANSI (CI renders styled help)
    assert "--host" in out and "--port" in out
