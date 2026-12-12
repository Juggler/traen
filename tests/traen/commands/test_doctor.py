"""`traen doctor`: which findings fail the command — the sync slot's alert (cron/run.sh).

`traen users pause` mutes one athlete's feed alarm: their findings are printed, never failing."""

from __future__ import annotations

import ast
import datetime as dt
import importlib
import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from traen.analytics import sync_health
from traen.cli import app

ACTIVE = "github|active"
PAUSED = "github|paused"


@pytest.fixture
def silent_feed(monkeypatch):
    """Every athlete's mirror carries one critical finding."""
    health = sync_health.SyncHealth(
        checked_on=dt.date(2026, 10, 13),
        findings=[sync_health.SyncFinding(code="SILENT_SYNC", severity="critical", detail="no wellness")],
    )
    monkeypatch.setattr(sync_health, "check_sync_health", lambda session: health)


def _provision(runner: CliRunner, *, pause: list[str]) -> dict[str, str]:
    """Each subject's athlete id, which the `--all` output names them by."""
    ids = {}
    for subject in (ACTIVE, PAUSED):
        added = runner.invoke(app, ["users", "add", subject, "--json"])
        assert added.exit_code == 0
        ids[subject] = json.loads(added.stdout)["athlete_id"]
    for subject in pause:
        assert runner.invoke(app, ["users", "pause", subject, "--json"]).exit_code == 0
    return ids


def test_a_paused_athletes_critical_is_reported_but_does_not_fail(silent_feed):
    runner = CliRunner()
    _provision(runner, pause=[ACTIVE, PAUSED])

    result = runner.invoke(app, ["doctor", "--all"])

    assert result.exit_code == 0, result.output
    assert result.output.count("SILENT_SYNC") == 2
    assert result.output.count("(feed alarm muted — not failing)") == 2


def test_an_active_athletes_critical_still_fails_beside_a_paused_one(silent_feed):
    runner = CliRunner()
    ids = _provision(runner, pause=[PAUSED])

    result = runner.invoke(app, ["doctor", "--all", "--json"])

    assert result.exit_code == 1, result.output
    reports = {r["athlete"]: r for r in json.loads(result.stdout)}
    assert reports[ids[PAUSED]]["paused"] is True
    assert reports[ids[ACTIVE]]["paused"] is False


def test_one_paused_athlete_named_by_hand_does_not_fail(silent_feed):
    runner = CliRunner()
    _provision(runner, pause=[PAUSED])

    assert runner.invoke(app, ["doctor", "--athlete", PAUSED]).exit_code == 0
    assert runner.invoke(app, ["doctor", "--athlete", PAUSED, "--strict"]).exit_code == 0
    assert runner.invoke(app, ["doctor", "--athlete", ACTIVE]).exit_code == 1


def test_one_athletes_failing_check_never_stops_the_others(monkeypatch):
    """`doctor --all` is the mirror-sync slot's dead-feed alarm. An athlete whose check raises is
    reported failed by the error's type alone, never its text, the next athlete is still checked,
    and the run exits 2 at the end (code review, item 21)."""
    import psycopg
    from sqlalchemy.exc import OperationalError

    healthy = sync_health.SyncHealth(checked_on=dt.date(2026, 10, 13), findings=[])
    calls: list[int] = []

    def check(session):
        calls.append(1)
        if len(calls) == 1:  # the first athlete, by subject order
            raise OperationalError("SELECT 1", {}, psycopg.OperationalError("password=hunter2 connection lost"))
        return healthy

    monkeypatch.setattr(sync_health, "check_sync_health", check)
    runner = CliRunner()
    ids = _provision(runner, pause=[])

    result = runner.invoke(app, ["doctor", "--all"])

    assert result.exit_code == 2, result.output
    assert len(calls) == 2
    assert f"athlete {ids[ACTIVE]}: [FAILED  ] the check raised OperationalError — not checked" in result.output
    assert f"athlete {ids[PAUSED]}: OK — no gaps found" in result.output
    assert "hunter2" not in result.output and "connection lost" not in result.output

    calls.clear()
    as_json = runner.invoke(app, ["doctor", "--all", "--json"])
    assert as_json.exit_code == 2
    reports = {r["athlete"]: r for r in json.loads(as_json.stdout)}
    assert reports[ids[ACTIVE]] == {"athlete": ids[ACTIVE], "paused": False, "check_failed": "OperationalError"}
    assert "check_failed" not in reports[ids[PAUSED]] and not reports[ids[PAUSED]].get("findings")


def test_doctor_reads_the_pause_without_the_routine_package():
    """The mute is ``users.routines_paused_at`` read directly: `traen/routine/` was deleted,
    and the feed alarm's mute must outlive it."""
    source = Path(importlib.import_module("traen.commands.doctor").__file__).read_text(encoding="utf-8")
    imported: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            imported |= {alias.name for alias in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported |= {node.module} | {f"{node.module}.{alias.name}" for alias in node.names}
    assert "traen.db.identity" in imported  # the scan sees the function-level imports
    assert not [m for m in imported if m == "traen.routine" or m.startswith("traen.routine.")]


# ── the privileges check: once per run, never muted ─────────────────────────────
#
# `pg_checkpoint` (a predefined NOLOGIN role that holds nothing) stands in for the read-only role, as in
# tests/traen/test_readonly_grants.py; the app role does not exist in a test cluster, so it is not checked.

STAND_IN = "pg_checkpoint"


@pytest.fixture
def reader_stand_in(monkeypatch):
    from sqlalchemy import create_engine, text
    from sqlalchemy.pool import NullPool

    from tests.traen.conftest import TEST_DATABASE_URL
    from traen.db import readonly_grants

    monkeypatch.setattr(readonly_grants, "READONLY_ROLE", STAND_IN)
    engine = create_engine(TEST_DATABASE_URL, poolclass=NullPool)

    def run(statement: str) -> None:
        with engine.begin() as conn:
            conn.execute(text(statement))

    yield run
    run(f"REVOKE ALL ON ALL TABLES IN SCHEMA public FROM {STAND_IN}")
    engine.dispose()


def test_without_the_roles_the_privileges_check_is_skipped():
    result = CliRunner().invoke(app, ["doctor", "--all"])

    assert result.exit_code == 0, result.output
    assert "privileges: skipped" in result.output


def test_a_fence_that_holds_passes(reader_stand_in):
    result = CliRunner().invoke(app, ["doctor", "--all"])

    assert result.exit_code == 0, result.output
    assert f"privileges: OK — {STAND_IN}" in result.output


def test_a_grant_on_a_secret_table_between_deploys_fails_the_doctor(reader_stand_in):
    reader_stand_in(f"GRANT SELECT ON garmin_credentials TO {STAND_IN}")

    result = CliRunner().invoke(app, ["doctor", "--all"])

    assert result.exit_code == 1, result.output
    assert f"PRIVILEGE_EXPOSED: {STAND_IN}: holds a privilege on garmin_credentials" in result.output


def test_the_stored_pages_content_readable_fails_the_doctor_and_keeps_the_json_a_list(reader_stand_in, silent_feed):
    reader_stand_in(f"GRANT SELECT (payload) ON page_cache TO {STAND_IN}")
    ids = _provision(CliRunner(), pause=[ACTIVE, PAUSED])  # muted feeds: only the exposure fails it

    result = CliRunner().invoke(app, ["doctor", "--all", "--json"])

    assert result.exit_code == 1, result.output
    assert [r["athlete"] for r in json.loads(result.stdout)] == [ids[s] for s in sorted([ACTIVE, PAUSED])]
    assert "holds a privilege on page_cache.payload" in result.stderr
